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
import subprocess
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
        "build": {"pe_imports": {}, "pe_dependency_closure": delivery.dependencies.classify({}, {})},
        "files": files,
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
    monkeypatch.setattr(delivery, "scan_pe", lambda root: ({}, {}))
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
    for name, value in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value.encode("utf-8"))
    monkeypatch.setattr(delivery, "MODULE_ROOTS", ("tools/start.py",))
    monkeypatch.setattr(delivery, "SOURCE_DATA", {"fixtures/proof.nwgraph"})
    wanted = set(files) - {"tools/unrelated.py", "tools/test_unrelated.py", "samples/large.mp4"}

    # The roster alone cannot qualify a carry: the staged member must follow
    # its indexed Git blob even when imports do not change and the working
    # copy already contains newer, unstaged bytes.
    def git(*args):
        return subprocess.check_output(["git", "-C", str(tmp_path), *args])

    git("init", "--quiet", "--object-format=sha1")
    git("config", "core.autocrlf", "false")
    git("add", "--", *files)
    indexed_sources = delivery.tracked_sources
    monkeypatch.setattr(delivery, "ROOT", tmp_path)
    monkeypatch.setattr(delivery, "tracked_sources", lambda: indexed_sources(tmp_path))
    before = delivery.stage_sources(tmp_path / "before")
    assert before.keys() == wanted
    name = "tools/direct.py"
    changed = b"from . import sibling\nrevision = 2\n"
    (tmp_path / name).write_bytes(changed)
    git("add", "--", name)
    expected = git("rev-parse", ":" + name).decode("ascii").strip()
    (tmp_path / name).write_bytes(b"import unrelated\n")
    (tmp_path / "tools/sibling.py").unlink()
    after = delivery.stage_sources(tmp_path / "after")
    assert before.keys() == after.keys()
    assert {path for path in after if after[path] != before[path]} == {name}
    assert after[name] == {"kind": "source", "blob": expected}
    assert (tmp_path / "after" / name).read_bytes() == changed
    assert (tmp_path / "after/tools/sibling.py").read_bytes() == b""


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


def _pe(normal=(), delay=()):
    return {"imports": sorted(normal), "delay_imports": sorted(delay)}


def test_complete_studio_dependency_census_collects_all_imports_and_providers():
    # Source-reviewed CPython OS imports and actual Tcl binary link names.
    # These are classification fixtures, not a replacement for the real PE scan.
    deps = delivery.dependencies
    images = {
        "python/python312.dll": _pe(["pathcch.dll", "api-ms-win-crt-runtime-l1-1-0.dll"]),
        "python/DLLs/_msi.pyd": _pe(["msi.dll", "python312.dll"]),
        "python/DLLs/tcl86t.dll": _pe(["zlib1.dll", "vcruntime140.dll", "netapi32.dll"]),
        "python/DLLs/zlib1.dll": _pe(["msvcrt.dll"]),
        "python/VCRUNTIME140.dll": _pe(["kernel32.dll"]),
        "python/DLLs/_ssl.pyd": _pe(["libcrypto-3-x64.dll"], ["unknown-a.dll", "msi.dll"]),
        "python/DLLs/libcrypto-3-x64.dll": _pe(["crypt32.dll", "unknown-b.dll"], ["unknown-a.dll"]),
        "dxc/dxc.exe": _pe(["dxcompiler.dll", "vcruntime140_1.dll"]),
        "dxc/dxcompiler.dll": _pe(["kernel32.dll"]),
    }
    audit = deps.classify(images, {"python/DLLs/broken.pyd": "invalid PE"})
    assert audit["required_system_dlls"] == sorted({
        "pathcch.dll", "msi.dll", "netapi32.dll", "msvcrt.dll", "kernel32.dll", "crypt32.dll"})
    assert audit["required_api_sets"] == ["api-ms-win-crt-runtime-l1-1-0.dll"]
    assert audit["missing_release_crt"] == ["dxc/vcruntime140_1.dll"]
    assert [(r["dll"], r["importer"]) for r in audit["blockers"]] == [
        ("unknown-a.dll", "python/DLLs/_ssl.pyd"),
        ("unknown-a.dll", "python/DLLs/libcrypto-3-x64.dll"),
        ("unknown-b.dll", "python/DLLs/libcrypto-3-x64.dll"),
    ]
    rows = {(r["importer"], r["dll"]): r for r in audit["imports"]}
    assert rows["python/DLLs/_msi.pyd", "python312.dll"]["provider"] == "python/python312.dll"
    assert rows["python/DLLs/tcl86t.dll", "zlib1.dll"]["provider"] == "python/DLLs/zlib1.dll"
    assert rows["python/DLLs/tcl86t.dll", "vcruntime140.dll"]["provider"] == "python/VCRUNTIME140.dll"
    assert rows["python/DLLs/_ssl.pyd", "unknown-a.dll"]["delay"] is True
    assert rows["python/DLLs/_ssl.pyd", "unknown-a.dll"]["normal"] is False
    message = deps.failure_message(audit)
    assert all(v in message for v in ("unknown-a.dll", "unknown-b.dll", "broken.pyd"))
    assert deps.classify(dict(reversed(list(images.items()))), audit["scan_errors"]) == audit


def test_studio_dependency_policy_does_not_admit_system32_or_debug_shortcuts():
    images = {
        "bin/nodewerk-studio-preview.exe": _pe(["vcruntime140.dll", "d3d12core.dll"]),
        "python/python.exe": _pe(["msi.dll", "vcruntime140_1d.dll",
                                    "api-ms-win-invalid.dll", "../foreign.dll", "foreign.dll"]),
        "python/msi.dll": _pe(),
        "dxc/foreign.dll": _pe(),
    }
    audit = delivery.dependencies.classify(images, {})
    reasons = {row["dll"]: row["resolution"] for row in audit["blockers"]}
    assert reasons == {
        "vcruntime140.dll": "forbidden-native-dynamic-crt",
        "d3d12core.dll": "forbidden-debug-or-vendor-runtime",
        "msi.dll": "forbidden-system-shadow",
        "vcruntime140_1d.dll": "forbidden-debug-or-vendor-runtime",
        "api-ms-win-invalid.dll": "unresolved",
        "../foreign.dll": "invalid-import-name",
        "foreign.dll": "unresolved",
    }
    assert not audit["missing_release_crt"]


def test_studio_dependency_scan_retains_other_images_after_bad_pe(tmp_path, monkeypatch):
    stage = tmp_path / "stage"
    names = [runtime.HELPER, runtime.HOST, runtime.PYTHON, runtime.DXC,
             "dxc/dxcompiler.dll", "dxc/dxil.dll", "python/DLLs/bad.pyd"]
    for name in names:
        path = stage / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"synthetic PE scan input")
    def read(path):
        if path.name == "bad.pyd":
            raise ValueError("invalid test PE")
        return _pe(["kernel32.dll"])
    monkeypatch.setattr(delivery, "read_pe", read)
    images, errors = delivery.scan_pe(stage)
    assert set(images) == set(names[:-1])
    assert errors == {"python/DLLs/bad.pyd": "invalid test PE"}
    (stage / runtime.HELPER).unlink()
    _, errors = delivery.scan_pe(stage)
    assert errors[runtime.HELPER] == "missing required PE root"


def test_failed_studio_dependency_closure_retains_full_diagnostic_report(tmp_path, monkeypatch):
    images = {"python/DLLs/one.pyd": _pe(["unknown-one.dll"], ["unknown-two.dll"]),
              "python/DLLs/two.pyd": _pe(["unknown-three.dll", "vcruntime140.dll"])}
    monkeypatch.setattr(delivery, "scan_pe", lambda stage: (images, {"bad.pyd": "invalid PE"}))
    monkeypatch.setattr(delivery, "redist_root", lambda: pytest.fail("blocked closure must not copy CRT"))
    report = tmp_path / "evidence" / "audit.json"
    ident = {"source_sha": "a" * 40, "pr_number": 12}
    with pytest.raises(ValueError) as err:
        delivery.close_pe_imports(tmp_path, report_path=report, identity=ident)
    data = runtime.read_json(report.read_bytes())
    assert data["status"] == "failed" and data["identity"] == ident
    assert all(name in str(err.value) and name in data["failure"]
               for name in ("unknown-one.dll", "unknown-two.dll", "unknown-three.dll", "bad.pyd"))
    assert data["passes"][0]["missing_release_crt"] == ["python/vcruntime140.dll"]
    assert data["app_local_redist"] == {}


def test_studio_dependency_closes_transitive_release_crt_without_reparsing(tmp_path, monkeypatch):
    stage = tmp_path / "stage"
    (stage / "python").mkdir(parents=True)
    redist = tmp_path / "redist/14.44.1/x64/Microsoft.VC143.CRT"
    redist.mkdir(parents=True)
    for dll in ("vcruntime140_1.dll", "vcruntime140.dll"):
        (redist / dll).write_bytes(dll.encode())
    images = {"python/python.exe": _pe(["vcruntime140_1.dll"])}
    scans, parsed = [], []
    def scan(path):
        scans.append(path)
        return images, {}
    def read(path):
        parsed.append(path.name)
        return _pe(["vcruntime140.dll"] if path.name == "vcruntime140_1.dll" else ["kernel32.dll"])
    monkeypatch.setattr(delivery, "scan_pe", scan)
    monkeypatch.setattr(delivery, "read_pe", read)
    monkeypatch.setattr(delivery, "redist_root", lambda: redist)
    report = tmp_path / "evidence" / "audit.json"
    audit, copied = delivery.close_pe_imports(stage, report_path=report, identity={"pr_number": 12})
    assert scans == [stage]
    assert parsed == ["vcruntime140_1.dll", "vcruntime140.dll"]
    assert not audit["missing_release_crt"] and not audit["blockers"]
    assert audit["required_system_dlls"] == ["kernel32.dll"]
    assert set(copied) == {"python/vcruntime140_1.dll", "python/vcruntime140.dll",
                           "licenses/vc-runtime/REDIST-NOTICE.txt"}
    data = runtime.read_json(report.read_bytes())
    assert data["status"] == "complete"
    assert len(data["passes"]) == 3
    assert data["passes"][-1] == audit


def test_studio_manifest_accepts_main_role_without_reinterpreting_candidate(tmp_path):
    root = tmp_path / "install"
    candidate, _ = fixture_install(root)
    assert runtime.validate_manifest(candidate) == candidate
    main = deepcopy(candidate)
    main["role"] = runtime.MAIN_ROLE
    main["identity"] = {
        **candidate["identity"], "role": "studio-main", "event": "push",
        "source_ref": "refs/heads/main", "pr_number": 0,
    }
    assert runtime.validate_manifest(main) == main
    with pytest.raises(ValueError):
        runtime.validate_manifest({**candidate, "role": runtime.MAIN_ROLE})
    with pytest.raises(ValueError):
        runtime.validate_manifest({**main, "role": runtime.ROLE})
