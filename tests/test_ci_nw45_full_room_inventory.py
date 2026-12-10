"""Portable controls for the input-only stage; no native success is synthesized."""
from dataclasses import replace
import io
import json
from pathlib import Path
import stat
import subprocess
import sys
import warnings
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools/ci"))
import nw45_full_room_inventory as inv


def pack(entries):
    with io.BytesIO() as raw:
        with zipfile.ZipFile(raw, "w") as archive, warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            for name, body in entries:
                archive.writestr(name, body)
        return raw.getvalue()


def sample(tmp_path, change=None):
    spec = replace(inv.HISTORY, role="inert-inventory-unit", names=frozenset({"receipt.json", "data/input"}))
    record = {"role": spec.role, "workflow_run": spec.run, "workflow_attempt": "1",
              "source_commit": spec.commit, "source_tree": spec.tree,
              "arm_order": list(inv.ARMS), "extent": [160, 90]}
    if change:
        record.update(change)
    receipt = json.dumps(record).encode()
    raw = pack([("receipt.json", receipt), ("data/input", b"fixture")])
    file = tmp_path / "fixture.zip"
    file.write_bytes(raw)
    return file, replace(spec, size=len(raw), digest=inv.nw.digest(raw), receipt=inv.nw.digest(receipt))


def test_inert_exact_inventory_is_not_an_authenticated_carrier(tmp_path):
    file, spec = sample(tmp_path)
    members, receipt = inv.read_archive(file, spec)
    assert members["data/input"] == b"fixture"
    assert receipt["role"] == "inert-inventory-unit"
    assert spec not in (inv.HISTORY, inv.STOCK)


@pytest.mark.parametrize("names", [[], ["a"], ["a", "a", "b"], ["a", "b", "c"], ["b", "A"],
                                   ["a", "../b"], ["a", "b/"], ["a", "x/b"], ["a", "x\\b"]])
def test_exact_inventory_rejects_missing_extra_duplicate_or_foreign_paths(names):
    raw = pack([(name, b"z") for name in names])
    with pytest.raises(ValueError, match="unexpected or duplicate"):
        inv.members(raw, frozenset({"a", "b"}))


def test_no_zip_links_or_special_files():
    member = zipfile.ZipInfo("a")
    member.external_attr = (stat.S_IFLNK | 0o777) << 16
    with pytest.raises(ValueError, match="nonordinary"):
        inv.members(pack([(member, b"target")]), {"a"})


@pytest.mark.parametrize("change", [{"role": "wall"}, {"workflow_run": "wrong"}, {"workflow_attempt": "2"},
                                   {"source_commit": "other"}, {"source_tree": "other"},
                                   {"arm_order": ["swatches", "room-after", "room-before"]}, {"extent": [90, 160]}])
def test_wrong_role_order_ref_or_provenance(tmp_path, change):
    file, spec = sample(tmp_path, change)
    with pytest.raises(ValueError):
        inv.read_archive(file, spec)


@pytest.mark.parametrize("field", ["digest", "receipt", "size"])
def test_enrollment_cannot_come_from_receipt(tmp_path, field):
    file, spec = sample(tmp_path)
    bad = replace(spec, **{field: spec.size + 1 if field == "size" else "0" * 64})
    with pytest.raises(ValueError):
        inv.read_archive(file, bad)


def test_cli_honest_missing_and_wrong_archive_precedence(tmp_path, capsys):
    full, stock = tmp_path/"full", tmp_path/"reader"
    args = ["--full-archive", str(full), "--reader-archive", str(stock)]
    assert inv.main(args) == 2
    assert json.loads(capsys.readouterr().out) == {"status": "UNAVAILABLE", "unavailable": [
        inv.HISTORY.role, inv.STOCK.role]}
    stock.write_bytes(b"not the enrolled reader archive")
    assert inv.main(args) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "INVALID"


def test_full_inputs_are_distinct_from_the_wall_artifact():
    assert not inv.READER & inv.HISTORY.names
    assert inv.READER <= inv.STOCK.names
    for artist, (size, _) in inv.FULL_NWP.items():
        assert f"{artist}/input.nwp" in inv.STOCK.names & inv.HISTORY.names
        if artist != "swatches":
            assert size > 100000
    assert "room-after/tick_540000.rgba32f" not in inv.HISTORY.names
    assert "room-after/tick_540000.rgba32f" in inv.STOCK.names


def test_rederive_full_observers_instead_of_one_wall():
    before, after = inv.nw.source_pair(ROOT, "HEAD")
    control, _ = inv.paired_swatches(before, after)
    assert inv.nw.digest(control) == "3ffeec12cbf504879d66ecafa5508f72e991951bbc49a295e972e59370b85688"
    for name, original in (("before", before), ("after", after)):
        graph = inv.nw.room_observer(original)
        inv.check_room_pin(name, graph)
        _, _, scene, production = inv.nw.parsed(graph)
        assert (len(scene["objects"]), len(scene["lights"])) == (200, 6)
        cam, = scene["cameras"][0]["shots"]
        assert cam["position"] == [-26, 4.2, -5.7] and cam["target"] == [-26, 4.2, -7.76]
        assert [production["rendering"][key] for key in ("width", "height")] == [160, 90]


def only_git(monkeypatch, revision):
    """Cold invocation: only fixed object lookups; refuse shells and helper launches."""
    allowed = {("rev-parse", "HEAD"), ("ls-tree", "-rz", revision, "--", *inv.nw.stock.BUILD_TREE),
               ("cat-file", "blob", inv.nw.BEFORE_BLOB),
               *(("show", revision + ":" + path) for path in (*inv.nw.rs.PINNED_SETUP_INPUTS, inv.nw.SOURCE))}
    launch = subprocess.Popen
    seen = []

    def checked(args, *rest, **kwargs):
        assert not kwargs.get("shell") and not kwargs.get("executable")
        assert isinstance(args, (list, tuple)) and list(args[:3]) == ["git", "-C", str(inv.ROOT)]
        assert tuple(args[3:]) in allowed
        seen.append(tuple(args[3:]))
        return launch(args, *rest, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", checked)
    return seen


@pytest.fixture
def inert_reader(tmp_path, monkeypatch):
    # Test-only service enrollment. No executable payloads or synthesized
    # native/compiler results: the public CLI always uses fixed real pins.
    revision = inv.git_read(ROOT, "rev-parse", "HEAD").decode().strip()
    before, after = inv.nw.source_pair(ROOT, revision)
    control, rows = inv.paired_swatches(before, after)
    outputs = {name: b"inert:" + name.encode() for name in inv.DERIVED}
    outputs[inv.PE] = b"x" * 819200
    files = {"reader/" + name: body for name, body in outputs.items()}
    files.update({"room-original-before.nwgraph": before, "room-original-after.nwgraph": after,
                  "swatches/swatches.nwgraph": control, "swatch-intervals.json": inv.nw.encode(rows).encode()})
    spec = replace(inv.STOCK, role="inert-stock-unit")
    receipt = {"role": spec.role, "workflow_run": spec.run, "workflow_attempt": "1", "source_commit": spec.commit,
               "source_tree": spec.tree, "arm_order": list(inv.ARMS), "extent": [160, 90],
               "reader": {"outputs": {name: inv.identity(body) for name, body in outputs.items()},
                          "source_closure": inv.CLOSURE},
               "setup": {p: inv.nw.digest(inv.git_read(ROOT, "show", revision + ":" + p)) for p in inv.nw.rs.PINNED_SETUP_INPUTS}}
    files["receipt.json"] = json.dumps(receipt).encode()
    raw = pack(files.items())
    file = tmp_path / "inert-reader.zip"
    file.write_bytes(raw)
    monkeypatch.setattr(inv, "STOCK", replace(spec, names=frozenset(files), size=len(raw),
                                               digest=inv.nw.digest(raw), receipt=inv.nw.digest(files["receipt.json"])))
    monkeypatch.setattr(inv, "PE_HASH", inv.nw.digest(outputs[inv.PE]))
    return revision, file


def test_cold_public_intake_explicit_git_only(inert_reader, tmp_path, capsys, monkeypatch):
    revision, stock = inert_reader
    seen = only_git(monkeypatch, revision)
    assert inv.main(["--full-archive", str(tmp_path/"absent"), "--reader-archive", str(stock)]) == 2
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "UNAVAILABLE" and report["reader"]["sha256"] == inv.PE_HASH
    assert ("cat-file", "blob", inv.nw.BEFORE_BLOB) in seen
    assert report["unavailable"] == [inv.HISTORY.role, "current canonical graph identity and source lowering",
                                     "independent current pinned Windows DXIL replay"]


@pytest.mark.parametrize("old_missing", [True, False])
def test_present_source_contradiction_wins_over_missing_full_archive(inert_reader, tmp_path, capsys,
                                                                    monkeypatch, old_missing):
    revision, stock = inert_reader
    original = inv.git_read
    def changed(root, *args):
        if old_missing and args[0] == "cat-file":
            raise subprocess.CalledProcessError(128, ["git"])
        if args == ("show", revision + ":" + inv.nw.SOURCE):
            return b"changed current editable room"
        return original(root, *args)
    monkeypatch.setattr(inv, "git_read", changed)
    assert inv.main(["--full-archive", str(tmp_path/"absent"), "--reader-archive", str(stock)]) == 1
    assert json.loads(capsys.readouterr().out) == {"status": "INVALID", "reason": "unexpected original after"}


@pytest.mark.parametrize("dirty,expected", [(True,1), (False,2)])
def test_unreadable_source_does_not_hide_later_divergence(inert_reader, tmp_path, capsys, monkeypatch, dirty, expected):
    _, stock = inert_reader
    ordinary = inv.ordinary_bytes
    def local(path):
        if path.name == "CMakeLists.txt":
            raise PermissionError("test-only unreadable tracked source")
        if dirty and path.name == "CMakePresets.json":
            return b"changed checkout bytes"
        return ordinary(path)
    monkeypatch.setattr(inv, "ordinary_bytes", local)
    assert inv.main(["--full-archive", str(tmp_path/"absent"), "--reader-archive", str(stock)]) == expected
    report = json.loads(capsys.readouterr().out)
    if dirty:
        assert report == {"status": "INVALID", "reason": "reader checkout differs: CMakePresets.json"}
    else:
        assert report["status"] == "UNAVAILABLE" and "reader source: CMakeLists.txt" in report["unavailable"]


@pytest.mark.parametrize("other,expected", [(b"wrong",1), (None,2)])
def test_unreadable_archive_is_not_divergent_and_cannot_mask_wrong_peer(tmp_path, capsys, monkeypatch, other, expected):
    full, stock = tmp_path/"full", tmp_path/"stock"
    full.write_bytes(b"present but unreadable")
    if other is not None:
        stock.write_bytes(other)
    original = Path.open
    def denied(path, *args, **kwargs):
        if path == full:
            raise PermissionError("denied")
        return original(path, *args, **kwargs)
    monkeypatch.setattr(Path, "open", denied)
    assert inv.main(["--full-archive", str(full), "--reader-archive", str(stock)]) == expected
    row = json.loads(capsys.readouterr().out)
    if other is None:
        assert row == {"status": "UNAVAILABLE", "unavailable": [inv.HISTORY.role, inv.STOCK.role]}
    else:
        assert row == {"status": "INVALID", "reason": inv.STOCK.role + ": service ZIP mismatch"}


@pytest.mark.parametrize("missing", ["before", "after"])
@pytest.mark.parametrize("contradiction", [False, True])
def test_one_missing_original_cannot_mask_other_derived_pin(inert_reader, tmp_path, capsys, monkeypatch,
                                                            missing, contradiction):
    revision, stock = inert_reader
    role = "after" if missing == "before" else "before"
    unavailable = (("cat-file", "blob", inv.nw.BEFORE_BLOB) if missing == "before"
                   else ("show", revision + ":" + inv.nw.SOURCE))
    git_read, read_bytes, observe = inv.git_read, inv.ordinary_bytes, inv.nw.room_observer
    def read(root, *args):
        if args == unavailable:
            raise subprocess.CalledProcessError(128, ["git"])
        return git_read(root, *args)
    def checkout(path):
        if missing == "after" and path == ROOT/inv.nw.SOURCE:
            raise FileNotFoundError("missing after checkout")
        return read_bytes(path)
    calls = []
    def room(raw):
        assert inv.nw.digest(raw) == inv.nw.ISOLATED_ORIGINAL[role]
        calls.append(role)
        return observe(raw) + (b"\n" if contradiction else b"")
    monkeypatch.setattr(inv, "git_read", read)
    monkeypatch.setattr(inv, "ordinary_bytes", checkout)
    monkeypatch.setattr(inv.nw, "room_observer", room)
    monkeypatch.setattr(inv, "paired_swatches", lambda *_: pytest.fail("paired transform without both originals"))
    only_git(monkeypatch, revision)
    assert inv.main(["--full-archive", str(tmp_path/"absent"), "--reader-archive", str(stock)]) == (
        1 if contradiction else 2)
    result = json.loads(capsys.readouterr().out)
    assert calls == [role]
    if contradiction:
        assert result == {"status": "INVALID", "reason": "wrong full near-camera room: " + role}
    else:
        assert result["status"] == "UNAVAILABLE" and f"original {missing} Git blob" in result["unavailable"]


@pytest.mark.parametrize("role", ["before", "after"])
def test_room_must_match_its_own_archived_full_graph(role):
    before, after = inv.nw.source_pair(ROOT, "HEAD")
    source = {"before": before, "after": after}[role]
    arm = "room-" + role
    full = {f"{arm}/{arm}.nwgraph": inv.nw.room_observer(source)}
    inv.check_room(role, source, {inv.HISTORY.role: (full, {})})
    full[f"{arm}/{arm}.nwgraph"] += b"\n"
    with pytest.raises(ValueError, match=arm + ": wrong full derived graph"):
        inv.check_room(role, source, {inv.HISTORY.role: (full, {})})


@pytest.mark.parametrize("before_git", [False, True])
@pytest.mark.parametrize("after_git", [False, True])
@pytest.mark.parametrize("after_checkout", [False, True])
@pytest.mark.parametrize("swatch_drift", [False, True])
def test_paired_swatch_veto_operand_matrix(inert_reader, tmp_path, capsys, monkeypatch,
                                          before_git, after_git, after_checkout, swatch_drift):
    revision, stock = inert_reader
    git_read, ordinary, pair = inv.git_read, inv.ordinary_bytes, inv.paired_swatches
    def git(root, *args):
        if ((args == ("cat-file", "blob", inv.nw.BEFORE_BLOB) and not before_git) or
                (args == ("show", revision + ":" + inv.nw.SOURCE) and not after_git)):
            raise FileNotFoundError()
        return git_read(root, *args)
    def read(path):
        if path == ROOT/inv.nw.SOURCE and not after_checkout:
            raise FileNotFoundError()
        return ordinary(path)
    called = []
    def derive(before, after):
        called.append(True)
        assert [inv.nw.digest(x) for x in (before, after)] == [
            inv.nw.ISOLATED_ORIGINAL[k] for k in ("before", "after")]
        control, rows = pair(before, after)
        return control + (b"\n" if swatch_drift else b""), rows
    monkeypatch.setattr(inv, "git_read", git)
    monkeypatch.setattr(inv, "ordinary_bytes", read)
    monkeypatch.setattr(inv, "paired_swatches", derive)
    only_git(monkeypatch, revision)
    available = before_git and (after_git or after_checkout)
    invalid = available and swatch_drift
    assert inv.main(["--full-archive", str(tmp_path/"absent"), "--reader-archive", str(stock)]) == (1 if invalid else 2)
    row = json.loads(capsys.readouterr().out)
    assert called == ([True] if available else [])
    if invalid:
        assert row == {"status": "INVALID", "reason": "wrong swatch or intervals"}
    else:
        assert row["status"] == "UNAVAILABLE"
        for existing, gap in ((before_git, "original before Git blob"), (after_git, "original after Git blob"),
                              (after_checkout, "editable room checkout")):
            assert (gap in row["unavailable"]) == (not existing)


def test_changed_after_checkout_is_not_a_paired_veto_operand(inert_reader, tmp_path, capsys, monkeypatch):
    revision, stock = inert_reader
    git_read, ordinary = inv.git_read, inv.ordinary_bytes
    def git(root, *args):
        if args == ("show", revision + ":" + inv.nw.SOURCE):
            raise FileNotFoundError()
        return git_read(root, *args)
    monkeypatch.setattr(inv, "git_read", git)
    monkeypatch.setattr(inv, "ordinary_bytes", lambda path: b"untrusted" if path == ROOT/inv.nw.SOURCE else ordinary(path))
    monkeypatch.setattr(inv, "paired_swatches", lambda *_: pytest.fail("untrusted checkout used"))
    assert inv.main(["--reader-archive", str(stock), "--full-archive", str(tmp_path/"absent")]) == 1
    assert json.loads(capsys.readouterr().out) == {"status": "INVALID", "reason": "unexpected original after"}
