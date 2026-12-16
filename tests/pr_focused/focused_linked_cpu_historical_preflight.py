"""Portable controls. No private artifact, helper or native receiver is used."""

from contextlib import contextmanager
from hashlib import sha1, sha256
from importlib.util import module_from_spec
from io import BytesIO
import json
import stat
import subprocess
import sys
from types import SimpleNamespace
import zipfile

import pytest

from tools.ci.pr_focused import linked_cpu_historical_preflight as check


identity = check.historical


def _pin(data):
    return len(data), sha256(data).hexdigest()


def _raw(obj):
    return json.dumps(obj).encode()


def _zip(members, *, link="", duplicate=""):
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, value in members.items():
            entry = zipfile.ZipInfo(name)
            entry.compress_type = zipfile.ZIP_DEFLATED
            if name == link:
                entry.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(entry, value)
        if duplicate:
            with pytest.warns(UserWarning):
                archive.writestr(duplicate, b"duplicate")
    return buffer.getvalue()


@pytest.fixture
def trial(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("unexpected process, network or receiver call")

    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr("socket.socket.connect", forbidden)
    root = tmp_path / "historical"
    rules = _raw({"dxc": {"1.8.2407": {"reported_banner": "dxcompiler.dll: 1.8 - 1.8.2407.7"}}}) + b"\n" * 15
    win = rules.replace(b"\n", b"\r\n")
    blobs = {check._RULES: rules, check._GOLDEN: b"{}",
             "tools/dependency.py": b"VALUE = 1\n",
             **{f"tools/ci/{name}.py": b"VALUE = 2\n" for name in check._VALIDATORS}}
    tree = bytearray()
    for path, data in blobs.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        oid = sha1(f"blob {len(data)}\0".encode() + data).hexdigest()
        tree.extend(f"100644 blob {oid} {len(data):7}\t{path}\0".encode())
    monkeypatch.setattr(identity, "_GIT_RULES", _pin(rules))
    monkeypatch.setattr(identity, "_WINDOWS_RULES", _pin(win))
    context = dict(check._PINS)
    selected = check._SELECTOR
    receipt = dict(schema="nodewerk-focused-tests-v1", requested=[selected], collected=[selected],
                   collection_skips=[], selection_failure=None, exit_code=0,
                   identity={k: v for k, v in context.items() if k != "selector"},
                   results={selected: dict(setup="passed", call="passed", teardown="passed")})
    items = {name: _raw(name) for name in check._MEMBERS}
    items.update({
        "tools.json": _raw(dict(identity_rules_sha256=_pin(win)[1], dxc_banner=identity._DXC_BANNER)),
        "owner.json": _raw(dict(helper="bound", work="private", retired=True)),
        "tracked.json": _raw(dict(digest="tracked")),
    })
    state = SimpleNamespace(root=root, receipt=receipt, context=context, items=items, calls=[],
                            revisions=[str(root), check._SOURCE, check._PINS["tree"], check._BLOB],
                            status=b"", rules=rules, config=b"")

    def packet():
        files = {f"{check._OUT}/{name}": raw for name, raw in items.items()}
        files[check._RECEIPT] = _raw(receipt)
        return files

    def seal():
        items[check._SEAL] = _raw(dict(role="linked-cpu.v1", identity=context, files={
            k: _pin(v)[1] for k, v in items.items() if k != check._SEAL}))

    def pin(raw=None):
        state.raw = raw if raw is not None else _zip(packet())
        monkeypatch.setattr(identity, "_ARCHIVE", _pin(state.raw))
        monkeypatch.setattr(identity, "_RECEIPT", _pin(_raw(receipt)))

    state.packet, state.seal, state.pin = packet, seal, pin
    seal()
    pin()

    def git(directory, command, *args):
        assert directory == root
        if command == "ls-tree":
            assert args == ("-r", "-z", "-l", check._PINS["tree"], "--", "tools", check._GOLDEN)
            return bytes(tree)
        return {"rev-parse": "\n".join(state.revisions).encode(), "status": state.status,
                "config": state.config, "cat-file": state.rules}[command]

    monkeypatch.setattr(check, "_git", git)

    def module(name, **kwargs):
        path = str(root / "tools/ci" / (name + ".py"))
        mod = SimpleNamespace(__file__=path, __spec__=SimpleNamespace(origin=path), **kwargs)
        monkeypatch.setitem(sys.modules, name, mod)
        return mod

    def read(path):
        return json.loads(path.read_bytes())

    def receive(out, record, role, selector, expected):
        state.calls.append("focus")
        state.folder = record.parent
        assert read(record) == receipt and role == "linked-cpu.v1" and selector == selected
        assert set(expected) == {"repository", "run_id", "run_attempt", "source_sha", "head_sha",
                                 "base_sha", "pr_number", "source_ref"}
        manifest = read(out / check._SEAL)
        received = {**read(record)["identity"], "selector": selector}
        actual = {name: _pin((out / name).read_bytes())[1] for name in items if name != check._SEAL}
        if manifest != dict(role=role, identity=received, files=actual):
            raise ValueError("unsealed payload")
        state.returned = received
        return received

    def owner(row):
        state.calls.append("owner")
        if row.get("retired") is not True:
            raise ValueError("owner active")

    def inventory(out, name):
        state.calls.append("inventory")
        assert name == check._SEAL and (out / name).is_file()

    def snapshot(revision):
        state.calls.append("snapshot")
        assert revision == check._SOURCE
        return "tracked"

    def worker(record, label, helper, inputs, work):
        state.calls.append(label)
        assert (helper, inputs, work) == ("bound", "tracked", "private")
        if record != label + ".json":
            raise ValueError("worker custody")

    linked = module("linked_cpu", ROOT=root, SELECTOR=selected, ROLE="linked-cpu.v1",
                    validate_owner=owner, inventory=inventory, snapshot=snapshot, check_worker=worker,
                    receive=forbidden, linux_main=forbidden, evaluate=forbidden)
    focused = module("focused_native_setup", ROOT=root, payload=module("payload", FILE=check._SEAL),
                     development=module("development", ROOT=root), receive=receive, read=read,
                     object_json=json.loads)
    state.linked, state.focused = linked, focused

    @contextmanager
    def validators(directory, sources):
        assert sources[root / "tools/ci/linked_cpu.py"] == b"VALUE = 2\n"
        check._origins(directory, linked, focused)
        yield linked, focused

    monkeypatch.setattr(check, "_validators", validators)
    state.run = lambda: check.preflight(root, identity._ARTIFACT_ID, state.raw)
    return state


@pytest.mark.parametrize("name", ["tools/ci/linked_cpu.py", "tools/ci/focused_native_setup.py",
                                  "tools/dependency.py", check._GOLDEN])
def test_clean_status_cannot_hide_modified_validator_or_dependency(trial, monkeypatch, name):
    def unexpected_import(*args):
        pytest.fail("modified checkout entered import path")

    monkeypatch.setattr(check, "_validators", unexpected_import)
    assert trial.status == b""
    source = trial.root / name
    source.write_bytes(b"x" * source.stat().st_size)
    with pytest.raises(ValueError, match="foreign historical source"):
        trial.run()
    assert not trial.calls


def test_import_uses_checked_bytes_and_rejects_foreign_source(trial):
    root = trial.root
    _, sources = check._checkout(root)
    finder = check._PinnedImports(root, sources)
    (root / "tools/dependency.py").write_bytes(b"raise AssertionError()\n")
    spec = finder.find_spec("dependency", [str(root / "tools")])
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.VALUE == 1
    assert not list(root.rglob("*.pyc"))
    (root / "tools/foreign.py").write_bytes(b"raise AssertionError()\n")
    with pytest.raises(ValueError, match="unpinned historical import"):
        finder.find_spec("foreign", [str(root / "tools")])


@pytest.mark.parametrize("key", [b"filter.local.clean", b"diff.external", b"diff.local.textconv"])
def test_refuse_local_drivers_before_worktree_inspection(trial, monkeypatch, key):
    def config_only(root, command, *args):
        assert command == "config"
        return key + b"\0"

    monkeypatch.setattr(check, "_git", config_only)
    with pytest.raises(ValueError, match="Git driver"):
        trial.run()


def test_singleton_retains_validator_context_and_sealed_inputs(trial, monkeypatch):
    original = identity.matches_historical_windows_rules

    def compare(**kwargs):
        assert kwargs["focused_context"] is trial.returned
        assert kwargs["artifact_zip"] is trial.raw
        assert kwargs["focused_receipt"] == _raw(trial.receipt)
        assert kwargs["git_rules"] == trial.rules
        assert trial.calls == ["focus", "owner", "inventory", "snapshot", "golden", "A", "B"]
        trial.calls.append("compare")
        return original(**kwargs)

    monkeypatch.setattr(identity, "matches_historical_windows_rules", compare)
    assert trial.run() is None
    assert trial.calls[-1] == "compare" and not trial.folder.exists()
    assert not list(trial.root.parent.rglob("verified.json"))


def test_raw_upload_authentication_precedes_zip_access(trial, monkeypatch):
    monkeypatch.setattr(check, "ZipFile", lambda *_: pytest.fail("unauthenticated ZIP opened"))
    for artifact, raw in ((float(identity._ARTIFACT_ID), trial.raw), (1, trial.raw),
                          (identity._ARTIFACT_ID, trial.raw + b"x")):
        with pytest.raises(ValueError, match="foreign focused upload"):
            check.preflight(trial.root, artifact, raw)


@pytest.mark.parametrize("case", ["duplicate", "link", "traversal", "case", "extra", "oversize", "helper"])
def test_member_custody(trial, case):
    files = trial.packet()
    name = check._RECEIPT
    if case == "helper":
        files[name] = b"Linux helper receipt"
    if case == "oversize":
        files[name] = b"x" * ((8 << 20) + 1)
    if case == "extra":
        files["foreign"] = b"x"
    if case in ("traversal", "case"):
        files["../" + name if case == "traversal" else name.upper()] = files.pop(name)
    trial.pin(_zip(files, **({case: name} if case in ("link", "duplicate") else {})))
    with pytest.raises(ValueError):
        trial.run()
    assert not trial.calls


@pytest.mark.parametrize("case", ["mixed", "resealed", "rules", "banner", "owner", "tracked", "worker"])
def test_reject_foreign_evidence(trial, case):
    if case in ("mixed", "resealed", "rules", "banner"):
        fields = json.loads(trial.items["tools.json"])
        if case == "banner":
            fields["dxc_banner"] += " "
        else:
            fields["identity_rules_sha256"] = identity._GIT_RULES[1]
        trial.items["tools.json"] = _raw(fields)
    elif case == "owner":
        trial.items["owner.json"] = _raw(dict(retired=False))
    elif case == "tracked":
        trial.items["tracked.json"] = _raw(dict(digest="other"))
    else:
        trial.items["A.json"] = trial.items["B.json"]
    if case != "mixed":
        trial.seal()
    if case != "resealed":  # An internally consistent foreign ZIP still loses its original pin.
        trial.pin()
    else:
        trial.raw = _zip(trial.packet())
    with pytest.raises(ValueError):
        trial.run()


@pytest.mark.parametrize("key,value", [
    ("requested", []), ("collected", ["foreign"]), ("collection_skips", ["skipped"]),
    ("selection_failure", "failed"), ("exit_code", False), ("exit_code", 0.0),
    ("results", {}), ("results", {check._SELECTOR: {"call": "passed"}}),
])
def test_bad_focused_record(trial, key, value):
    trial.receipt[key] = value
    trial.pin()
    with pytest.raises(ValueError, match="singleton"):
        trial.run()


def test_extra_result(trial):
    trial.receipt["results"]["other"] = trial.receipt["results"][check._SELECTOR]
    trial.pin()
    with pytest.raises(ValueError, match="singleton"):
        trial.run()


@pytest.mark.parametrize("key", sorted(set(check._PINS) - {"selector"}))
def test_foreign_returned_context(trial, key):
    value = trial.context[key]
    trial.context[key] = trial.receipt["identity"][key] = float(value) if key == "pr_number" else value + "!"
    trial.seal()
    trial.pin()
    with pytest.raises(ValueError, match="context"):
        trial.run()


@pytest.mark.parametrize("case", ["checkout", "revision", "tree", "blob", "dirty", "root", "origin"])
def test_wrong_checkout_or_validator(trial, case):
    if case == "dirty":
        trial.status = b"?? foreign"
    elif case == "root":
        trial.focused.ROOT = trial.root.parent
    elif case == "origin":
        trial.linked.__file__ = str(trial.root.parent / "linked_cpu.py")
    else:
        trial.revisions[["checkout", "revision", "tree", "blob"].index(case)] += "!"
    with pytest.raises(ValueError):
        trial.run()
    assert not trial.calls


@pytest.mark.parametrize("member", [check._RECEIPT, f"{check._OUT}/{check._SEAL}",
                                     f"{check._OUT}/tools.json", f"{check._OUT}/A/linked.nwp"])
def test_check_complete_snapshot_after_comparison(trial, monkeypatch, member):
    def drift(**kwargs):
        path = trial.folder / member
        path.chmod(0o600)
        path.write_bytes(b"alteration")
        path.chmod(0o400)
        return True

    monkeypatch.setattr(identity, "matches_historical_windows_rules", drift)
    with pytest.raises(ValueError, match="snapshot member changed"):
        trial.run()
