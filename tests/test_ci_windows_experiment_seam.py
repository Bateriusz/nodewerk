"""Exact local release handoff using the existing producer/consumer commands."""
from copy import deepcopy
from pathlib import Path
import stat
import subprocess
from zipfile import ZipFile, ZipInfo

import pytest

from tools.ci import release_inputs
from tools.ci import windows_experiment as experiment
from tools.ci import windows_experiment_seam as seam
from test_ci_windows_experiment import ATTEMPT, CONFIGS, SOURCE, plan


@pytest.fixture
def release(tmp_path):
    producer = tmp_path / "producer"
    consumer = tmp_path / "consumer"
    producer.mkdir()
    consumer.mkdir()
    tools = {
        "CMAKE_TOOLCHAIN_FILE": "toolchain.cmake", "CMAKE_CXX_COMPILER": "cl.exe",
        "CMAKE_LINKER": "link.exe", "NW_DXC_EXECUTABLE": "dxc.exe",
        "CMAKE_MAKE_PROGRAM": "ninja.exe",
    }
    for folder in (producer, consumer):
        facts = [f"{k}:STRING={v}" for k, v in release_inputs.EXPECTED.items()]
        for key, exe in tools.items():
            path = folder / exe
            path.write_bytes(exe.encode())
            facts.append(f"{key}:FILEPATH={path}")
        (folder / "CMakeCache.txt").write_text("\n".join(facts) + "\n", encoding="utf-8")
    for index, member in enumerate(release_inputs.MEMBERS):
        item = producer / member
        item.parent.mkdir(parents=True, exist_ok=True)
        item.write_bytes(f"non-executable fixture input {index}".encode())
    root = Path(__file__).resolve().parents[1]
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    for relative in ("tools/film_readback.py", "tools/ci/profile_command.py"):
        script = checkout / relative
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_bytes((root / relative).read_bytes())
    def git(path, *args):
        return subprocess.check_output(["git", "-C", str(path), *args], text=True).strip()
    git(checkout, "init", "-q")
    git(checkout, "add", "tools")
    git(checkout, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
        "commit", "-qm", "Fixture exact readback checkout")
    bound_plan = plan() | {"revision": git(checkout, "rev-parse", "HEAD"),
                           "tree": git(checkout, "rev-parse", "HEAD^{tree}")}
    bound_source = SOURCE | {key: bound_plan[key] for key in ("revision", "tree")}
    scope = seam.scope_for(bound_plan, bound_source, CONFIGS, CONFIGS[0]["id"], ATTEMPT)
    payload = tmp_path / "payload"
    manifest_sha = seam.stage(producer, payload, scope)
    archive = tmp_path / "artifact.zip"
    def zip_up(extra=None):
        with ZipFile(archive, "w") as target:
            for name in sorted(seam.FILES | {seam.MANIFEST}):
                if not isinstance(extra, ZipInfo) or extra.filename != name:
                    target.write(payload / name, name)
            if extra is not None:
                target.writestr(extra, b"foreign")
    zip_up()
    def metadata():
        direct = {"artifact_id": "1024", "archive_sha256": seam.sha(archive),
                  "manifest_sha256": manifest_sha}
        attest = ("Attest " + seam.stem(scope) + " " + experiment.digest(scope)
                  + " " + " ".join(direct[n] for n in ("artifact_id", "archive_sha256", "manifest_sha256")))
        def step(n, command):
            return {"name": command, "status": "completed", "conclusion": "success", "number": n}
        steps = [step(8, "Upload " + seam.stem(scope)), step(9, attest)]
        jobs = [{"name": seam.expected_job_name(scope), "id": 137, "status": "completed",
                 "conclusion": "success", "run_id": int(ATTEMPT["run"]),
                 "run_attempt": int(ATTEMPT["attempt"]), "steps": steps}]
        artifact = {"id": int(direct["artifact_id"]), "expired": False, "name": seam.artifact_name(scope),
                    "digest": "sha256:" + direct["archive_sha256"], "workflow_run": {"id": int(ATTEMPT["run"])},
                    "size_in_bytes": archive.stat().st_size}
        return direct, jobs, artifact
    def prepare(override=None):
        direct, jobs, artifact = metadata()
        request = {"direct": direct, "jobs": jobs, "artifact": artifact, "archive": archive,
                   "consumer_build": consumer, "repo": checkout, "output": tmp_path / "private-readback",
                   "dxc": consumer / "dxc.exe"}
        if override:
            override(request)
        return seam.prepare_readback(bound_plan, bound_source, CONFIGS, CONFIGS[0]["id"], ATTEMPT, **request)
    return {"producer": producer, "consumer": consumer, "payload": payload, "archive": archive,
            "scope": scope, "prepare": prepare, "zip_up": zip_up, "metadata": metadata,
            "checkout": checkout, "git": git}


def test_verified_template_is_imported_without_moving_build_state_and_keeps_stock_readback(release):
    bound = release["prepare"]()
    assert bound.cwd == release["checkout"]
    command = bound.argv
    root = Path(__file__).resolve().parents[1]
    workflow = (root / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "python tools/ci/profile_command.py tools/film_readback.py --out build/scalable-readback" in workflow
    assert command[1:3] == ("tools/ci/profile_command.py", "tools/film_readback.py")
    assert command[3::2] == ("--out", "--template", "--dxc", "--revision")
    assert command[-1] == release["scope"]["identity"]["revision"]
    assert not Path(command[4]).exists()
    assert Path(command[6]) == release["consumer"] / release_inputs.MEMBERS[0]
    assert all((release["producer"] / n).read_bytes() == (release["consumer"] / n).read_bytes()
               for n in release_inputs.MEMBERS)
    assert str(release["producer"]) not in (release["consumer"] / "CMakeCache.txt").read_text()
    assert not (release["payload"] / "CMakeCache.txt").exists()


@pytest.mark.parametrize("mismatch", ["job-attempt", "job-failed", "ambiguous-job", "bare-name",
                                      "variant", "out-of-order", "digest", "wrong-tool", "wrong-dxc"])
def test_readback_never_receives_a_foreign_release_template(release, mismatch):
    def modify(row):
        if mismatch == "job-attempt":
            row["jobs"][0]["run_attempt"] -= 1
        elif mismatch == "job-failed":
            row["jobs"][0]["conclusion"] = "failure"
        elif mismatch == "ambiguous-job":
            row["jobs"].append(deepcopy(row["jobs"][0]))
        elif mismatch == "bare-name":
            row["jobs"][0]["name"] = "release-template"
        elif mismatch == "variant":
            row["artifact"]["name"] = row["artifact"]["name"].replace("p2-1x2", "p3-2x2")
        elif mismatch == "out-of-order":
            row["jobs"][0]["steps"][1]["number"] = 1
        elif mismatch == "digest":
            row["artifact"]["digest"] = "sha256:" + "1"*64
        elif mismatch == "wrong-tool":
            (row["consumer_build"] / "cl.exe").write_bytes(b"different compiler")
        elif mismatch == "wrong-dxc":
            row["dxc"] = row["consumer_build"] / "link.exe"
    with pytest.raises(ValueError):
        release["prepare"](modify)
    assert not any((release["consumer"] / n).exists() for n in release_inputs.MEMBERS)


@pytest.mark.parametrize("change", ["foreign-path", "linked-member", "changed-bytes", "file-flip"])
def test_archive_and_member_validation_precedes_any_install(release, change):
    if change == "foreign-path":
        release["zip_up"]("../unexpected")
    elif change == "linked-member":
        link = ZipInfo(release_inputs.MEMBERS[0])
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        release["zip_up"](link)
    elif change == "changed-bytes":
        (release["payload"] / release_inputs.MEMBERS[0]).write_bytes(b"substituted data")
        release["zip_up"]()
    def modify(info):
        if change == "file-flip":
            # This mutation occurs after direct/independent metadata has been read.
            with info["archive"].open("ab") as stream:
                stream.write(b"new bytes")
    with pytest.raises(ValueError, match="inventory|manifest|byte hash"):
        release["prepare"](modify)
    assert not any((release["consumer"] / n).exists() for n in release_inputs.MEMBERS)

def test_dirty_or_foreign_checkout_is_rejected_before_any_install(release):
    checkout, git = release["checkout"], release["git"]
    child = checkout / "tools/film_readback.py"
    original = child.read_bytes()
    child.write_bytes(original + b"\n# dirty")
    with pytest.raises(ValueError, match="exact clean planned"):
        release["prepare"]()
    child.write_bytes(original)
    # Identical committed tree, wrong HEAD: caller still presents expected
    # revision/tree and correct artifact metadata, which is not sufficient.
    git(checkout, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
        "commit", "--allow-empty", "-qm", "Different HEAD, same tree")
    with pytest.raises(ValueError, match="exact clean planned"):
        release["prepare"]()
    assert not any((release["consumer"] / n).exists() for n in release_inputs.MEMBERS)


def test_zip_uses_verified_private_stream_and_detects_path_replacement(release, monkeypatch):
    action_zip = seam.ZipFile
    archive = release["archive"]
    replacement = archive.with_name("different.zip")
    replacement.write_bytes(archive.read_bytes())

    def swap(snapshot):
        assert not isinstance(snapshot, Path)
        assert snapshot.read(4) == b"PK\x03\x04"
        snapshot.seek(0)
        replacement.replace(archive)
        return action_zip(snapshot)

    monkeypatch.setattr(seam, "ZipFile", swap)
    with pytest.raises(ValueError, match="archive was replaced"):
        release["prepare"]()
    assert not any((release["consumer"] / n).exists() for n in release_inputs.MEMBERS)


def test_index_flags_cannot_hide_a_modified_readback_child(release):
    checkout = release["checkout"]
    relative = "tools/ci/profile_command.py"
    release["git"](checkout, "update-index", "--assume-unchanged", relative)
    path = checkout / relative
    path.write_bytes(path.read_bytes() + b"\n# hidden modification")
    assert release["git"](checkout, "status", "--porcelain") == ""
    with pytest.raises(ValueError, match="modified or linked child scripts"):
        release["prepare"]()
    assert not any((release["consumer"] / n).exists() for n in release_inputs.MEMBERS)
