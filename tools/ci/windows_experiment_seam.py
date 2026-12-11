"""Local-only NW-54 protocol for the stock release-template/readback seam.

No runner, GitHub request or workflow entrypoint is registered here.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path
import shutil
import stat
import sys
import tempfile
from zipfile import ZipFile

from tools.ci import portable_partition, release_inputs
from tools.ci import windows_experiment as experiment


FORMAT = "nodewerk-windows-experiment-release-template-v1"
MAX_BYTES = 96 * 1024 * 1024
MANIFEST = "experiment-release-template.json"
FILES = frozenset((*release_inputs.MEMBERS, "release-signature.json"))
ROLE = "release-template"
OWNER = "windows-production"


def require(condition, message):
    experiment.require(condition, message)


def is_link(path):
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def fresh_path(path):
    require(path.is_absolute() and path.parent.is_dir() and path.resolve() == path
            and not path.exists() and not is_link(path),
            "expected new absolute path under an ordinary existing directory")


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def scope_for(plan, identity, configurations, variant, attempt):
    """Derive authority from the caller's independently authenticated stock plan."""
    spec = experiment.describe(plan, identity, configurations)
    require(variant in spec["policies"] and spec["policies"][variant]["kind"] == "production-target",
            "release-template transfer requires a selected production experiment")
    release = spec["obligations"].get("producer:release-template")
    readback = spec["obligations"].get("witness:native-readback-1440p")
    require(release is not None and readback is not None,
            "release template and readback must both be selected by the exact stock plan")
    require(experiment.closed(attempt, ("run", "attempt"))
            and all(experiment.matches(experiment.NUMBER, x) for x in attempt.values()),
            "invalid run/attempt for release-template transfer")
    return {"identity": spec["identity"], "spec": spec["digest"], "variant": variant,
            "role": ROLE, "owner": OWNER, "shard": "0", **attempt}


def stem(scope):
    return "nw54-" + ROLE + "-" + scope["variant"]


def artifact_name(scope):
    return f"{stem(scope)}-{scope['run']}-{scope['attempt']}-{scope['spec']}"


def expected_job_name(scope):
    # Exact full name, never basename matching like the historical wait path.
    return "NW54 " + scope["variant"] + " / " + ROLE


@dataclass(frozen=True)
class Upload:
    artifact_id: str
    archive_sha256: str
    manifest_sha256: str
    size: int


def bind_upload(scope, direct, jobs, artifact):
    """Validate a direct output against raw Actions jobs/artifact API data.

    Caller supplies independently fetched metadata after source auth. This
    fixture-facing adapter has no GitHub transport or ability to authorize jobs.
    """
    keys = ("artifact_id", "archive_sha256", "manifest_sha256")
    require(experiment.closed(direct, keys)
            and experiment.matches(experiment.NUMBER, direct["artifact_id"])
            and all(experiment.matches(experiment.HASH, direct[k]) for k in keys[1:]),
            "malformed direct upload metadata")
    matching = [job for job in jobs if job.get("name") == expected_job_name(scope)]
    require(len(matching) == 1, "missing or duplicate exact producer job")
    job = matching[0]
    require(type(job.get("id")) is int and job["id"] > 0
            and type(job.get("run_id")) is int and job["run_id"] == int(scope["run"])
            and type(job.get("run_attempt")) is int and job["run_attempt"] == int(scope["attempt"])
            and job.get("status") == "completed" and job.get("conclusion") == "success",
            "producer must eventually succeed in the current attempt")
    steps = job.get("steps", [])
    attestation = ("Attest " + stem(scope) + " " + experiment.digest(scope)
                   + " " + " ".join(direct[key] for key in keys))
    uid = f"Upload {stem(scope)}"
    def step(name):
        candidates = [s for s in steps if s.get("name") == name]
        require(len(candidates) == 1 and all(s.get("status") == "completed"
                and s.get("conclusion") == "success" and type(s.get("number")) is int
                and s["number"] > 0 for s in candidates), "missing or unsuccessful immutable upload step")
        return candidates[0]["number"]
    require(step(uid) < step(attestation), "attestation precedes upload")
    size = artifact.get("size_in_bytes")
    artifact_run = artifact.get("workflow_run") or {}
    require(type(artifact.get("id")) is int and artifact["id"] == int(direct["artifact_id"])
            and artifact.get("name") == artifact_name(scope) and artifact.get("expired") is False
            and artifact.get("digest") == "sha256:" + direct["archive_sha256"]
            and type(artifact_run.get("id")) is int and artifact_run["id"] == int(scope["run"])
            and type(size) is int and 0 < size <= MAX_BYTES,
            "stale, cross-variant or corrupt artifact metadata")
    return Upload(direct["artifact_id"], direct["archive_sha256"], direct["manifest_sha256"], size)


def stage(build, destination, scope):
    fresh_path(destination)
    release_inputs.stage(build, destination)
    inventory = {n: sha(destination / n) for n in sorted(FILES)}
    manifest = destination / MANIFEST
    manifest.write_bytes(portable_partition.canonical({"schema": FORMAT, "scope": scope,
                                                       "files": inventory}) + b"\n")
    return sha(manifest)


def _unpack(archive, folder, binding, scope):
    # Independently bound stored and downloaded sizes; do not assume that
    # the API's storage accounting equals the downloaded archive byte count.
    require(archive.is_file() and not is_link(archive)
            and 0 < archive.stat().st_size <= MAX_BYTES and sha(archive) == binding.archive_sha256,
            "archive size or byte hash does not match authenticated upload")
    with ZipFile(archive) as source:
        rows = source.infolist()
        allowed = FILES | {MANIFEST}
        require(len(rows) == len(allowed) and {r.filename for r in rows} == allowed
                and sum(r.file_size for r in rows) <= MAX_BYTES and not any(
                    r.is_dir() or (stat.S_IFMT(r.external_attr >> 16) not in (0, stat.S_IFREG))
                    or r.flag_bits & 1 for r in rows), "unsafe or incomplete release archive inventory")
        for row in rows:
            path = folder / row.filename
            path.parent.mkdir(parents=True, exist_ok=True)
            with source.open(row) as incoming, path.open("xb") as outgoing:
                shutil.copyfileobj(incoming, outgoing)
    manifest = folder / MANIFEST
    require(sha(manifest) == binding.manifest_sha256, "unattested release manifest")
    value = portable_partition.read_json(manifest)
    require(experiment.closed(value, ("schema", "scope", "files"))
            and value["schema"] == FORMAT and value["scope"] == scope
            and value["files"] == {n: sha(folder / n) for n in sorted(FILES)},
            "stale, foreign or damaged release manifest")


def _install(archive, binding, scope, consumer_build):
    """Authenticate and install only the stock three inputs in a local tree."""
    require(consumer_build.is_absolute() and consumer_build.resolve() == consumer_build
            and consumer_build.is_dir() and not is_link(consumer_build), "invalid local configured build")
    for name in release_inputs.MEMBERS:
        item = consumer_build / name
        require(item.resolve() == item and not item.exists() and not is_link(item),
                "release destination already occupied or linked")
    with tempfile.TemporaryDirectory(prefix="nw54-release-") as d:
        unpacked = Path(d)
        _unpack(archive, unpacked, binding, scope)
        # Existing helper compares the local compiler/linker/DXC/Ninja bytes
        # and effective release configuration before copying any member.
        release_inputs.install(consumer_build, unpacked)
    return consumer_build / release_inputs.MEMBERS[0]


def _readback_command(repo, output, template, dxc, plan):
    """Construct, but do not run, the unchanged stock independent witness."""
    fresh_path(output)
    require(plan["groups"]["film"] is True and plan["groups"]["native"] is True
            and plan["jobs"][OWNER] is True, "stock readback unselected")
    require(repo.is_absolute() and repo.resolve() == repo
            and (repo / "tools/film_readback.py").is_file()
            and (repo / "tools/ci/profile_command.py").is_file()
            and template.is_absolute() and template.is_file() and not is_link(template)
            and dxc.is_absolute() and dxc.is_file() and not is_link(dxc)
            and not output.is_relative_to(repo), "readback requires fresh isolated scratch and verified local tools")
    return [sys.executable, "tools/ci/profile_command.py", "tools/film_readback.py",
            "--out", str(output), "--template", str(template),
            "--dxc", str(dxc), "--revision", plan["revision"]]


def prepare_readback(plan, identity, configurations, variant, attempt, *,
                     direct, jobs, artifact, archive, consumer_build, repo, output, dxc):
    """Verify the release input and prepare, but never execute, readback.

    The caller supplies the already authenticated plan and its independently
    observed attempt job/artifact records. No Windows tool is launched here.
    """
    scope = scope_for(plan, identity, configurations, variant, attempt)
    binding = bind_upload(scope, direct, jobs, artifact)
    fresh_path(output)
    require(repo.is_absolute() and repo.resolve() == repo and not output.is_relative_to(repo)
            and dxc.is_absolute() and dxc.resolve() == dxc and dxc.is_file()
            and dxc.name.lower() == "dxc.exe"
            and sha(dxc) == release_inputs.configuration(consumer_build)["tools"]["NW_DXC_EXECUTABLE"],
            "readback does not use the configured pinned DXC or isolated scratch")
    template = _install(archive, binding, scope, consumer_build)
    return _readback_command(repo, output, template, dxc, plan)
