"""Local candidate readback of authenticated NW56 role archives, not a workflow."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import tempfile
from zipfile import ZipFile

import product_plan as pp

LIMIT = 48 * 1024 * 1024
ID = re.compile(r"[1-9][0-9]{0,19}")


def need(condition, reason):
    if not condition:
        raise ValueError(reason)


def run_identity(environ=None):
    environ = os.environ if environ is None else environ
    run, attempt, repo = (environ.get(key, "") for key in
                          ("GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT", "GITHUB_REPOSITORY"))
    need(ID.fullmatch(run) and ID.fullmatch(attempt)
         and re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo),
         "NW56 role replay requires the exact repository/run/attempt")
    return run, attempt, repo


def artifact_name(role, plan, attempt, receipt_sha):
    role_id = pp.NW56_PROOFS[role][1].removesuffix(".v1")
    return f"{role_id}-{attempt}-{plan['id']}-{receipt_sha}"


def attestation_step(role, plan, identity, binding):
    run, attempt, repository = identity
    # The canonical digest keeps the actual Actions step name short while
    # binding its complete exact source, attempt, archive and reader outputs.
    seal = pp.digest({"role": role, "plan": plan["id"], "run": run, "attempt": attempt,
                      "repository": repository, **binding})
    return f"Attest NW56 upload {role} {seal}"


def authenticated(role, plan, needs, jobs, metadata, *, identity):
    owner, _ = pp.NW56_PROOFS[role]
    need(role in pp.nw56_selected_roles(plan), "unselected NW56 role")
    pp.require_job(plan, needs, owner)
    binding = pp.nw56_upload_outputs(role, needs[owner]["outputs"])
    run, attempt, _ = identity
    candidates = [job for job in jobs if job.get("name") == owner and job.get("run_id") == int(run)
                  and job.get("run_attempt") == int(attempt)]
    need(len(candidates) == 1 and candidates[0].get("status") == "completed"
         and candidates[0].get("conclusion") == "success",
         f"{role}: no unique successful owner in the exact current attempt")
    steps = candidates[0].get("steps", [])

    def successful(name):
        found = [step for step in steps if step.get("name") == name]
        need(len(found) == 1 and found[0].get("status") == "completed"
             and found[0].get("conclusion") == "success" and type(found[0].get("number")) is int
             and found[0]["number"] >= 1, f"{role}: missing successful exact upload/attestation step")
        return found[0]["number"]

    uploaded = successful("Upload immutable NW56 " + role)
    attested = successful(attestation_step(role, plan, identity, binding))
    need(uploaded < attested, f"{role}: attestation did not follow its own upload")
    prerequisite = ("Verify neutral spatial filtering and native hot reload (four 64x48 frames)"
                    if role == pp.NW56_RELOAD else "Prepare NW56 stock Release swatch reader")
    observed = successful(prerequisite)
    need(observed < uploaded, f"{role}: original observed reader did not complete before capture upload")

    need(isinstance(metadata, dict) and metadata.get("id") == int(binding["artifact_id"])
         and metadata.get("name") == artifact_name(role, plan, attempt, binding["receipt_sha256"])
         and metadata.get("expired") is False
         and metadata.get("digest") == "sha256:" + binding["archive_sha256"]
         and metadata.get("workflow_run", {}).get("id") == int(run)
         and type(metadata.get("size_in_bytes")) is int and 1 <= metadata["size_in_bytes"] <= LIMIT,
         f"{role}: foreign/expired archive, wrong attempt name or unexpected service digest")
    return binding


def unpack(archive, target, expected, digest, size):
    need(archive.is_file() and not archive.is_symlink() and archive.stat().st_size == size <= LIMIT,
         "NW56 artifact archive missing, linked or unexpected size")
    # Keep one handle from digest verification through strict extraction. Names
    # are drawn only from the readback verifier's closed file inventory.
    with archive.open("rb") as source:
        need(hashlib.file_digest(source, "sha256").hexdigest() == digest,
             "NW56 archive bytes differ from authenticated service digest")
        source.seek(0)
        with ZipFile(source) as payload:
            rows = payload.infolist()
            dirs = {parent.as_posix() for name in expected for parent in PurePosixPath(name).parents
                    if parent.as_posix() != "."}
            names = [entry.filename.removesuffix("/") for entry in rows]
            actual = {entry.filename for entry in rows if not entry.is_dir()}
            duplicates = len(names) - len(set(names))
            expanded = sum(entry.file_size for entry in rows)
            missing, extra = expected - actual, actual - expected

            def describe(members):
                # Archive names are untrusted: bound and escape diagnostic text.
                sample = ", ".join(ascii(name[:160]) for name in sorted(members)[:5])
                return f"{len(members)} [{sample}]"

            need(not duplicates and not missing and not extra and expanded <= LIMIT,
                 "NW56 archive has missing, duplicated, extra or unbounded contents: "
                 f"missing={describe(missing)} extra={describe(extra)} "
                 f"duplicates={duplicates} expanded_bytes={expanded} limit={LIMIT}")
            for entry in rows:
                mode = stat.S_IFMT(entry.external_attr >> 16)
                need(not entry.flag_bits & 1 and
                     ((entry.is_dir() and entry.filename.removesuffix("/") in dirs and
                       entry.file_size == 0 and mode in (0, stat.S_IFDIR)) or
                      (not entry.is_dir() and mode in (0, stat.S_IFREG))),
                     "NW56 archive has a linked, encrypted or foreign entry")
            target.mkdir()
            for entry in rows:
                if not entry.is_dir():
                    dest = target / entry.filename
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with payload.open(entry) as src, dest.open("xb") as out:
                        shutil.copyfileobj(src, out)


def verify_roles(plan, needs, evidence):
    """Run actual independent B/C verifiers, never accept a self-reported verdict."""
    selected = pp.nw56_selected_roles(plan)
    need(isinstance(evidence, dict) and set(evidence) == {"jobs", "artifacts"}
         and isinstance(evidence["jobs"], list) and all(isinstance(j, dict) for j in evidence["jobs"])
         and isinstance(evidence["artifacts"], dict) and set(evidence["artifacts"]) == set(selected),
         "NW56 local evidence must contain exactly the selected role archives and job metadata")
    identity = run_identity()
    imports = {}
    if pp.NW56_SWATCH in selected:
        import neutral_rounded_rect_swatches as swatches
        imports[pp.NW56_SWATCH] = (set(swatches.LIMITS), swatches.verify)
    if pp.NW56_RELOAD in selected:
        import neutral_two_light_reload as lights
        imports[pp.NW56_RELOAD] = (lights.EVIDENCE_FILES | {lights.RECEIPT}, lights.verify)
    with tempfile.TemporaryDirectory(prefix="nw56-native-readback-") as work:
        root = Path(work).resolve(strict=True)
        seen_ids = set()
        for role in selected:
            item = evidence["artifacts"][role]
            need(isinstance(item, dict) and set(item) == {"archive", "metadata"}
                 and isinstance(item["archive"], str), "NW56 role lacks an archive or exact service metadata")
            binding = authenticated(role, plan, needs, evidence["jobs"], item["metadata"], identity=identity)
            need(binding["artifact_id"] not in seen_ids, "NW56 roles cannot consume the same artifact")
            seen_ids.add(binding["artifact_id"])
            files, verifier = imports[role]
            dest = root / role
            try:
                unpack(Path(item["archive"]), dest, files, binding["archive_sha256"],
                       item["metadata"]["size_in_bytes"])
            except ValueError as error:
                raise ValueError(f"{role}: {error}") from error
            if role == pp.NW56_RELOAD:
                verifier(dest, plan, binding["receipt_sha256"], binding["spatial_sha256"])
            else:
                verifier(dest, plan, binding["receipt_sha256"], binding["reader_attestation_sha256"])


def verify_hosted_roles(plan, needs):
    """Use only the current run's successful owner steps and service ZIPs."""
    import json
    import subprocess

    identity = run_identity()
    run, attempt, repository = identity
    need(os.environ.get("GITHUB_ACTIONS") == "true" and bool(os.environ.get("GH_TOKEN")),
         "hosted NW56 readback requires the current read-only Actions token")
    def api(endpoint, *flags):
        return json.loads(subprocess.check_output(
            ["gh", "api", endpoint, *flags], timeout=30))
    pages = api(f"repos/{repository}/actions/runs/{run}/attempts/{attempt}/jobs?per_page=100",
                "--paginate", "--slurp")
    need(isinstance(pages, list) and pages, "missing exact attempt job inventory")
    jobs = [job for page in pages for job in page["jobs"]]
    need(len(jobs) == pages[0]["total_count"], "incomplete exact attempt job inventory")
    with tempfile.TemporaryDirectory(prefix="nw56-hosted-artifacts-") as directory:
        evidence = {"jobs": jobs, "artifacts": {}}
        for role in pp.nw56_selected_roles(plan):
            owner, _ = pp.NW56_PROOFS[role]
            binding = pp.nw56_upload_outputs(role, needs[owner]["outputs"])
            artifact_id = binding["artifact_id"]
            endpoint = f"repos/{repository}/actions/artifacts/{artifact_id}"
            metadata = api(endpoint)
            authenticated(role, plan, needs, jobs, metadata, identity=identity)
            path = Path(directory) / (role + ".zip")
            with path.open("xb") as target:
                subprocess.run(["gh", "api", endpoint + "/zip"], stdout=target,
                               check=True, timeout=60)
            evidence["artifacts"][role] = {"archive": str(path), "metadata": metadata}
        verify_roles(plan, needs, evidence)


def emit_upload_attestation(role):
    import json
    plan = json.loads(os.environ["PLAN"])
    pp.check(plan)
    binding = pp.nw56_upload_outputs(role, {
        role + "_artifact_id": os.environ["NW56_ARTIFACT_ID"],
        role + "_archive_sha256": os.environ["NW56_ARCHIVE_SHA"],
        role + "_receipt_sha256": os.environ["NW56_RECEIPT_SHA"],
        role + ("_spatial_sha256" if role == pp.NW56_RELOAD else "_reader_attestation_sha256"):
            os.environ["NW56_READER_SHA"],
    })
    name = attestation_step(role, plan, run_identity(), binding)
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        print("name=" + name, file=output)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=tuple(pp.NW56_PROOFS))
    emit_upload_attestation(parser.parse_args().role)
