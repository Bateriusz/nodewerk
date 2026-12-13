"""Portable policy tests for NW-57 Studio candidate packaging.

These use tiny synthetic bytes solely to exercise manifest/path/selection
validation, never to qualify the real Windows runtime or supply a package.
"""
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import stat
import sys
import tarfile
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from ci import studio_distribution as delivery
import studio_runtime as runtime


@pytest.mark.parametrize("name", ["", ".", "..", "../x", "a/../x", "/x", "C:/x",
    "a\\x", "a//x", "a/./x", "a/x.", "a/x ", "a/nul.txt", "a/x:stream", "a/CON",
    "a/x\x00", "a/x?"])
def test_studio_package_rejects_unsafe_windows_paths(name):
    with pytest.raises(ValueError):
        runtime.safe_name(name)


def fixture_install(root):
    root.mkdir()
    ident = {"role": "focused-tests", "event": "workflow_dispatch",
             "source_sha": "a" * 40, "head_sha": "a" * 40, "tree": "b" * 40,
             "source_ref": "refs/heads/topic", "repository": "example/nodewerk",
             "pr_number": 12, "run_id": "123", "run_attempt": "1"}
    files = {}
    sources = {}
    for name in sorted(runtime.REQUIRED | {"python/tcl/tcl8.6/init.tcl", "python/tcl/tk8.6/tk.tcl"}):
        raw = name.encode()
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        digest = hashlib.sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest()
        files[name] = {"size": len(raw), "sha256": runtime.sha(path),
                       "origin": {"kind": "source", "blob": digest}}
        sources[name] = digest
    record = {
        "schema": 1, "role": runtime.ROLE, "identity": ident,
        "python": {"version": "3.12.16", "sha256": runtime.PYTHON_SHA256},
        "dxc": {"version": "1.8.2407", "sha256": runtime.DXC_SHA256},
        "tcl": "python/tcl/tcl8.6", "tk": "python/tcl/tk8.6",
        "native_digest": {"role": "nw57.portable-digest.v1", "source": ident["source_sha"],
                          "tree": ident["tree"],
                          "helper": {"path": runtime.HELPER, "sha256": files[runtime.HELPER]["sha256"]},
                          "golden": {"path": runtime.GOLDEN, "sha256": files[runtime.GOLDEN]["sha256"]}},
        "build": {"pe_imports": {}}, "files": files,
    }
    (root / runtime.MANIFEST).write_bytes(delivery.canonical_json(record))
    return record, sources


def test_studio_install_fails_closed_for_missing_changed_extra_and_wrong_pin(tmp_path):
    root = tmp_path / "install"
    record, _ = fixture_install(root)
    assert runtime.verify_install(root) == record
    member = root / runtime.HELPER
    raw = member.read_bytes()
    member.unlink()
    with pytest.raises(ValueError, match="inventory"):
        runtime.verify_install(root)
    member.write_bytes(raw + b"bad")
    with pytest.raises(ValueError, match="SHA-256"):
        runtime.verify_install(root)
    member.write_bytes(raw)
    (root / "unexpected.txt").write_text("extra")
    with pytest.raises(ValueError, match="inventory"):
        runtime.verify_install(root)
    (root / "unexpected.txt").unlink()
    bad = deepcopy(record)
    bad["python"]["sha256"] = "0" * 64
    with pytest.raises(ValueError, match="pin"):
        runtime.validate_manifest(bad)
    bad = deepcopy(record)
    bad["native_digest"]["source"] = "c" * 40
    with pytest.raises(ValueError, match="NW-02"):
        runtime.validate_manifest(bad)
    assert runtime.verify_install(root) == record


def test_studio_zip_readback_rejects_extra_foreign_and_nonregular_members(tmp_path, monkeypatch):
    stage = tmp_path / "stage"
    record, sources = fixture_install(stage)
    zip_path = tmp_path / "studio.zip"
    delivery.write_zip(stage, zip_path)
    # This unit tests the byte/source manifest verifier only; the focused
    # Windows delivery test invokes the genuine PE inspector.
    monkeypatch.setattr(delivery, "pe_records", lambda root: {})
    assert delivery.verify_zip(zip_path, tmp_path / "extracted", record["identity"], sources) == record
    foreign = dict(sources)
    foreign["LICENSE"] = "f" * 40
    with pytest.raises(ValueError, match="source closure"):
        delivery.verify_zip(zip_path, tmp_path / "foreign", record["identity"], foreign)
    with zipfile.ZipFile(zip_path, "a") as archive:
        archive.writestr("unexpected.txt", b"extra")
    with pytest.raises(ValueError, match="incomplete"):
        delivery.verify_zip(zip_path, tmp_path / "extra", record["identity"], sources)
    bad_zip = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad_zip, "w") as archive:
        archive.writestr("../escaped", b"bad")
    with pytest.raises(ValueError, match="unsafe"):
        delivery.verify_zip(bad_zip, tmp_path / "bad", record["identity"], sources)
    assert not (tmp_path / "escaped").exists()
    link_zip = tmp_path / "link.zip"
    with zipfile.ZipFile(link_zip, "w") as archive:
        info = zipfile.ZipInfo("link")
        info.create_system = 3
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(info, "outside")
    with pytest.raises(ValueError, match="nonregular"):
        delivery.verify_zip(link_zip, tmp_path / "link", record["identity"], sources)


def test_studio_source_closure_only_includes_tracked_runtime_dependencies(tmp_path, monkeypatch):
    files = {
        "tools/start.py": "import direct\nfrom ci import utility\nimport importlib\n"
                          "def lazy():\n    import lazy_module\n    importlib.import_module('dynamic')\n",
        "tools/direct.py": "from . import sibling\n" ,
        "tools/sibling.py": "",
        "tools/ci/__init__.py": "",
        "tools/ci/utility.py": "from . import helper\n",
        "tools/ci/helper.py": "",
        "tools/lazy_module.py": "",
        "tools/dynamic.py": "",
        "tools/unrelated.py": "",
        "tools/test_unrelated.py": "",
        "shaders/template.hlsl": "x",
        "schemas/contract.json": "{}",
        "fixtures/proof.nwgraph": "proof",
        "samples/large.mp4": "not included",
    }
    tracked = {}
    for name, value in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value, encoding="utf-8")
        tracked[name] = "a" * 40
    monkeypatch.setattr(delivery, "MODULE_ROOTS", ("tools/start.py",))
    monkeypatch.setattr(delivery, "SOURCE_DATA", {"fixtures/proof.nwgraph"})
    assert set(delivery.source_selection(tmp_path, tracked)) == set(files) - {
        "tools/unrelated.py", "tools/test_unrelated.py", "samples/large.mp4"}


def test_python_asset_selection_requires_reviewed_immutable_runtime_pin(monkeypatch):
    def asset(ident, name, digest, size):
        return {"id": ident, "name": name, "digest": "sha256:" + digest,
                "size": size, "state": "uploaded",
                "browser_download_url": f"https://github.com/{delivery.PYTHON_REPOSITORY}/releases/download/{delivery.PYTHON_TAG}/{name}"}
    release = {"id": delivery.PYTHON_RELEASE, "tag_name": delivery.PYTHON_TAG,
               "immutable": True, "draft": False, "assets": [
        asset(delivery.PYTHON_ASSET, delivery.PYTHON_NAME, runtime.PYTHON_SHA256, delivery.PYTHON_SIZE),
        asset(delivery.LICENSE_ASSET, delivery.LICENSE_NAME, delivery.LICENSE_SHA256, delivery.LICENSE_SIZE),
    ]}
    monkeypatch.setattr(delivery, "api", lambda url: release)
    install, licenses = delivery.python_assets()
    assert install["sha256"] == runtime.PYTHON_SHA256 and licenses["asset"] == delivery.LICENSE_ASSET
    assert licenses["sha256"] == delivery.LICENSE_SHA256
    release["assets"][1]["digest"] = "sha256:" + "0" * 64
    with pytest.raises(ValueError, match="foreign"):
        delivery.python_assets()
    release["assets"][1]["digest"] = "sha256:" + delivery.LICENSE_SHA256
    release["immutable"] = False
    with pytest.raises(ValueError, match="immutable"):
        delivery.python_assets()
    release["immutable"] = True
    release["assets"][0]["digest"] = "sha256:" + "0" * 64
    with pytest.raises(ValueError, match="foreign"):
        delivery.python_assets()


@pytest.mark.parametrize("kind", ["path", "link"])
def test_python_tar_rejects_traversal_and_links(tmp_path, kind):
    archive = tmp_path / "python.tar.gz"
    with tarfile.open(archive, "w:gz") as tf:
        member = tarfile.TarInfo("../outside" if kind == "path" else "python/link")
        if kind == "link":
            member.type = tarfile.SYMTYPE
            member.linkname = "../outside"
            tf.addfile(member)
        else:
            member.size = 3
            tf.addfile(member, io.BytesIO(b"bad"))
    stage = tmp_path / "stage"
    stage.mkdir()
    with pytest.raises(ValueError):
        delivery.extract_python(archive, stage)
    assert not (tmp_path / "outside").exists()


def _dxc_zip(path, *, omit=None, notice=False, alias=False):
    with zipfile.ZipFile(path, "w") as archive:
        for name in ("bin/x64/dxc.exe", "bin/x64/dxcompiler.dll", "bin/x64/dxil.dll",
                     *delivery.DXC_LICENSES):
            if name != omit:
                archive.writestr(name, name.encode())
        if notice:
            archive.writestr(delivery.DXC_NOTICE, b"archive notices")
        if alias:
            archive.writestr("license-ms.txt", b"duplicate")


def test_dxc_exact_distribution_licenses_and_pinned_source_notice(tmp_path, monkeypatch):
    archive = tmp_path / "dxc.zip"
    _dxc_zip(archive)
    raw = b"synthetic test source notice"
    monkeypatch.setattr(delivery, "DXC_NOTICE_SIZE", len(raw))
    monkeypatch.setattr(delivery, "DXC_NOTICE_SHA256", hashlib.sha256(raw).hexdigest())
    monkeypatch.setattr(delivery, "DXC_NOTICE_BLOB", hashlib.sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest())
    monkeypatch.setattr(delivery, "request", lambda url: io.BytesIO(raw))
    stage = tmp_path / "stage"
    notice = delivery.extract_dxc(archive, stage)
    assert notice["kind"] == "upstream-source"
    assert notice["sha256"] == delivery.DXC_NOTICE_SHA256
    assert (stage / "licenses/dxc" / delivery.DXC_NOTICE).read_bytes() == raw
    for name in delivery.DXC_LICENSES:
        assert (stage / "licenses/dxc" / name).read_bytes() == name.encode()
    assert (stage / "dxc/dxc.exe").read_bytes() == b"bin/x64/dxc.exe"


def test_dxc_uses_notice_from_verified_archive_if_present(tmp_path, monkeypatch):
    archive = tmp_path / "dxc.zip"
    _dxc_zip(archive, notice=True)
    monkeypatch.setattr(delivery, "request", lambda url: pytest.fail("unnecessary notice download"))
    result = delivery.extract_dxc(archive, tmp_path / "stage")
    assert result == {"kind": "archive", "member": delivery.DXC_NOTICE,
                      "sha256": hashlib.sha256(b"archive notices").hexdigest()}


@pytest.mark.parametrize("name", ["LICENSE-LLVM.txt", "LICENSE-MS.txt", "LICENSE-MIT.txt", "bin/x64/dxil.dll"])
def test_dxc_missing_license_or_binary_fails_closed(tmp_path, monkeypatch, name):
    archive = tmp_path / "dxc.zip"
    _dxc_zip(archive, omit=name, notice=True)
    monkeypatch.setattr(delivery, "request", lambda url: pytest.fail("incomplete archive must fail"))
    stage = tmp_path / "stage"
    with pytest.raises(ValueError, match="missing required members"):
        delivery.extract_dxc(archive, stage)
    assert not stage.exists()


def test_dxc_rejects_case_alias_and_corrupt_source_notice(tmp_path, monkeypatch):
    duplicate = tmp_path / "duplicate.zip"
    _dxc_zip(duplicate, alias=True)
    with pytest.raises(ValueError, match="case-aliased"):
        delivery.extract_dxc(duplicate, tmp_path / "duplicate-stage")
    archive = tmp_path / "dxc.zip"
    _dxc_zip(archive)
    monkeypatch.setattr(delivery, "request", lambda url: io.BytesIO(b"x" * delivery.DXC_NOTICE_SIZE))
    with pytest.raises(ValueError, match="pinned release"):
        delivery.extract_dxc(archive, tmp_path / "bad-stage")
