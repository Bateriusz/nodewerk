"""Portable controls for the input-only stage; no native success is synthesized."""
from dataclasses import replace
import io
import json
from pathlib import Path
import stat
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
    assert json.loads(capsys.readouterr().out) == {"status": "UNAVAILABLE", "missing_archives": [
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
    originals, graphs, _ = inv.sources(ROOT, "HEAD")
    assert len(originals) == 2
    assert list(graphs) == list(inv.ARMS)
    assert inv.nw.digest(graphs["swatches"]) == "3ffeec12cbf504879d66ecafa5508f72e991951bbc49a295e972e59370b85688"
    for arm in inv.ARMS[1:]:
        _, _, scene, production = inv.nw.parsed(graphs[arm])
        assert (len(scene["objects"]), len(scene["lights"])) == (200, 6)
        cam, = scene["cameras"][0]["shots"]
        assert cam["position"] == [-26, 4.2, -5.7] and cam["target"] == [-26, 4.2, -7.76]
        assert [production["rendering"][key] for key in ("width", "height")] == [160, 90]
