"""NW-57 trusted main delivery/verification primitives; no candidate execution.

Run on the integrated source in the existing Production Demos workflow.
All transfers are bounded, authenticated and tied to the exact run attempt.
The independent verifier never executes binaries/scripts from the archive.
"""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

import studio_distribution as delivery
from production_transfer import (TRANSFER_SECONDS, authenticate as authenticate_transfer,
                                 own_transfer, require_owned_cutoff)

runtime = delivery.runtime
require = runtime.require
sha = runtime.sha
canonical = delivery.canonical_json
SOURCE_REPO = "Bateriusz/nodewerk"
VERIFIED_ROLE = "nw57.studio-verified-main.v1"
MAX_TRANSFER = 512 * 1024**2
PRODUCER_RECEIPT = "studio-main-receipt.json"
VERIFIED_RECEIPT = "studio-verified-receipt.json"
ORIGINAL_RECEIPT = "studio-original-zip.json"
# Already bounded by the existing Studio verify job's 15-minute timeout.
VERIFY_JOB_SECONDS = 15 * 60
CHECKSUM = "SHA256SUMS.txt"


def hex40(value):
    return runtime.hex_string(value, 40)


def hex64(value):
    return runtime.hex_string(value, 64)


def number(value):
    return type(value) is int and value > 0


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def asset_name(identity, zip_digest):
    runtime.validate_identity(identity, runtime.MAIN_ROLE)
    require(hex64(zip_digest), "invalid Studio ZIP digest")
    return f"nodewerk-studio-win-x64-{identity['source_sha']}-{zip_digest}.zip"


class Redirect(urllib.request.HTTPRedirectHandler):
    """Do not forward credentials to signed storage/public download redirects."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        require(urllib.parse.urlsplit(newurl).scheme == "https",
                "non-HTTPS GitHub download redirect")
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirected is not None and urllib.parse.urlsplit(req.full_url).netloc != urllib.parse.urlsplit(newurl).netloc:
            redirected.remove_header("Authorization")
        return redirected


class GitHub:
    def __init__(self, token=None):
        self.token = token
        self.opener = urllib.request.build_opener(Redirect())

    def request(self, url, *, accept="application/vnd.github+json", limit=8 * 1024**2):
        parsed = urllib.parse.urlsplit(url)
        require(parsed.scheme == "https" and parsed.netloc == "api.github.com"
                and not parsed.username and not parsed.password, "foreign GitHub endpoint")
        headers = {"Accept": accept, "User-Agent": "nodewerk-nw57-studio",
                   "X-GitHub-Api-Version": "2026-03-10"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with self.opener.open(req, timeout=60) as response:
                raw = response.read(limit + 1)
        except urllib.error.HTTPError as error:
            raise RuntimeError(f"GitHub GET {parsed.path}: HTTP {error.code}") from None
        require(len(raw) <= limit, "oversized GitHub response")
        return raw

    def json(self, path):
        require(path.startswith("/repos/" + SOURCE_REPO + "/"), "unexpected GitHub API path")
        return runtime.read_json(self.request("https://api.github.com" + path))


def main_fresh(api, identity):
    runtime.validate_identity(identity, runtime.MAIN_ROLE)
    require(identity["repository"] == SOURCE_REPO, "foreign Studio delivery repository")
    base = f"/repos/{SOURCE_REPO}"
    source = identity["source_sha"]
    main = api.json(base + "/commits/main")
    require(main["sha"] == source and main["commit"]["tree"]["sha"] == identity["tree"],
            "Studio source is no longer exact main")
    # Use the same accepted merged-PR ownership contract as Production Demos.
    # A page with 100 results is conservatively rejected unless it has a match.
    prs = api.json(base + f"/commits/{source}/pulls?per_page=100")
    require(any(p.get("merged_at") and p.get("merge_commit_sha") == source
                and p.get("base", {}).get("ref") == "main"
                and p.get("base", {}).get("repo", {}).get("full_name") == SOURCE_REPO
                for p in prs), "Studio main has no associated merged PR")


def run_artifact(api, identity, artifact_id, archive_digest, *, stage):
    """Authenticate actual producer/verify job and immutable Actions transfer."""
    require(stage == "build" and number(artifact_id) and hex64(archive_digest),
            "invalid Studio transfer request")
    runtime.validate_identity(identity, runtime.MAIN_ROLE)
    require(identity["repository"] == SOURCE_REPO, "foreign Studio transfer repository")
    run_id = int(identity["run_id"])
    attempt = int(identity["run_attempt"])
    name = f"studio-{stage}-{identity['source_sha']}-{run_id}-{attempt}"
    base = f"/repos/{SOURCE_REPO}"
    size = authenticate_transfer(lambda path: api.json(base + path), run_id=run_id, attempt=attempt,
                                 source=identity["source_sha"], branch="main", event="push",
                                 job_name="studio-build", upload_name="Transfer the main Studio package for independent verification",
                                 artifact_id=artifact_id, name=name, sha256=archive_digest)
    raw = api.request(f"https://api.github.com{base}/actions/artifacts/{artifact_id}/zip",
                      accept="application/octet-stream", limit=size)
    require(len(raw) == size and digest(raw) == archive_digest, "Studio transfer byte count/digest differs")
    return raw


def extract_transfer(raw, destination):
    """Actions transport ZIP, separate from the sealed inner Studio ZIP."""
    import io
    destination.mkdir(parents=True, exist_ok=False)
    found = set()
    size = 0
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        require(0 < len(archive.infolist()) <= 12, "unexpected Studio transfer inventory")
        for info in archive.infolist():
            name = info.filename.rstrip("/") if info.is_dir() else info.filename
            runtime.safe_name(name)
            mode = stat.S_IFMT(info.external_attr >> 16)
            require(name.casefold() not in found and not info.flag_bits & 1
                    and mode in (0, stat.S_IFDIR if info.is_dir() else stat.S_IFREG),
                    "unsafe Studio transfer member")
            found.add(name.casefold())
            size += info.file_size
            require(size <= MAX_TRANSFER, "oversized Studio transfer expansion")
            target = destination / name
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                delivery.write_new(target, archive.read(info))
    return {name for name in runtime.ordinary_tree(destination)}


def verify_producer(producer, identity, root):
    runtime.validate_identity(identity, runtime.MAIN_ROLE)
    require(isinstance(producer, dict) and set(producer) == {
        "schema", "role", "identity", "archive", "archive_sha256", "archive_bytes",
        "manifest_sha256", "smoke", "scope", "installation_negative_checks", "publication_readiness",
    } and producer["schema"] == 1 and producer["role"] == runtime.MAIN_ROLE
            and producer["identity"] == identity and producer["publication_readiness"] is False
            and hex64(producer["archive_sha256"]) and hex64(producer["manifest_sha256"])
            and producer["archive"] == asset_name(identity, producer["archive_sha256"])
            and producer["installation_negative_checks"] == ["missing-helper", "changed-helper"]
            and producer["scope"] == "same-job ZIP readback and relocated packaged GUI/compile smoke; no GPU or public publication",
            "foreign or incomplete Studio producer receipt")
    archive = root / producer["archive"]
    require(type(producer["archive_bytes"]) is int and 0 < producer["archive_bytes"] <= MAX_TRANSFER
            and archive.is_file() and archive.stat().st_size == producer["archive_bytes"]
            and sha(archive) == producer["archive_sha256"],
            "producer Studio ZIP differs from receipt")
    require((root / CHECKSUM).read_bytes() == (
        producer["archive_sha256"] + "  " + producer["archive"] + "\n").encode("ascii"),
        "producer checksum differs")
    smoke = producer["smoke"]
    require(isinstance(smoke, dict) and smoke.get("role") == runtime.MAIN_ROLE
            and smoke.get("source") == identity["source_sha"] and smoke.get("python") == "3.12.16"
            and smoke.get("tcl") == smoke.get("tk") == "8.6.15"
            and isinstance(smoke.get("dxc_version"), str) and smoke["dxc_version"].startswith("1.8.2407")
            and smoke.get("native_host_started") is True and smoke.get("actual_tk_window") is True
            and smoke.get("actual_gpu_preview") is False and hex64(smoke.get("package_sha256"))
            and all(isinstance(smoke.get(key), str) and re.fullmatch(r"sha256:v1:[0-9a-f]{64}", smoke[key])
                    for key in ("edited_digest", "shader_identity", "binding_identity")),
            "foreign or incomplete Studio hosted smoke")
    return archive


def verify_external(install, manifest, sources, upstream, acquisition):
    """Compare every retained upstream member to independent pinned extraction.

    The currently qualified runtime needs no extra app-local VS CRT copying.
    If upstream/toolchain changes introduce one, stop for a reviewed independent
    redistributable-byte pin instead of claiming Linux verified producer-only DLLs.
    """
    require(manifest["python"] == acquisition["python"] and manifest["dxc"] == acquisition["dxc"],
            "independently acquired upstream identity differs")
    observed = runtime.ordinary_tree(upstream)
    native = {runtime.HELPER, runtime.HOST}
    launch = {"README.txt": delivery.readme(manifest["identity"]).encode("ascii"),
              "Launch Nodewerk Studio.cmd": delivery.LAUNCHER.encode("ascii")}
    files = manifest["files"]
    require(set(files) == set(observed) | set(sources) | native | set(launch)
            and not (set(observed) & set(sources)), "unclassified extra Studio payload")
    require(manifest["build"]["app_local_redist"] == {}, "unreviewed additional release CRT bytes")
    for name, path in observed.items():
        row = files[name]
        if name.startswith("python/"):
            origin = {"kind": "python", "asset": delivery.PYTHON_ASSET, "member": name}
        elif name.startswith("licenses/python/"):
            origin = {"kind": "python-license", "asset": delivery.LICENSE_ASSET}
        elif name == "licenses/dxc/" + delivery.DXC_NOTICE:
            origin = {"kind": "dxc", "notice": acquisition["dxc"]["notice"]}
        else:
            origin = {"kind": "dxc", "archive_sha256": runtime.DXC_SHA256}
        require(row["origin"] == origin and row["size"] == path.stat().st_size
                and row["sha256"] == sha(path), "upstream Studio bytes differ: " + name)
    for name in native:
        require(files[name]["origin"] == {"kind": "native", "source": manifest["identity"]["source_sha"]},
                "foreign native source identity")
    for name, raw in launch.items():
        require(files[name]["origin"] == {"kind": "launcher"} and (install / name).read_bytes() == raw,
                "foreign Studio launcher/readme")
    build = manifest["build"]
    require(build["profile"] == "release" and build["configuration"] == "MinSizeRel"
            and build["authoring_runtime"] is True and build["dlss"] is False
            and build["helper"] == {"sha256": files[runtime.HELPER]["sha256"], "golden_vectors": True}
            and isinstance(build["toolchain"].get("msvc"), str)
            and build["toolchain"]["msvc"].startswith("14.44.")
            and build["toolchain"].get("sdk", "").rstrip("\\/") == "10.0.26100.0",
            "foreign native Studio producer contract")


def receive_main(api, identity, artifact_id, archive_digest, work):
    """Owned producer stage: freshness, exact original ZIP and safe extraction."""
    main_fresh(api, identity)
    work.mkdir(parents=True, exist_ok=False)
    with delivery.phase("independent-producer-transfer"):
        raw = run_artifact(api, identity, artifact_id, archive_digest, stage="build")
        outer = work / "producer"
        names = extract_transfer(raw, outer)
        root = outer / "delivery"
        producer_raw = (root / PRODUCER_RECEIPT).read_bytes()
        archive = verify_producer(runtime.read_json(producer_raw), identity, root)
        require(names == {"studio-dependency-audit.json", "delivery/" + PRODUCER_RECEIPT,
                          "delivery/" + CHECKSUM, "delivery/" + archive.name},
                "unexpected Studio producer transfer members")
        delivery.write_new(work / ORIGINAL_RECEIPT, canonical({
            "identity": identity, "id": artifact_id, "archive_sha256": archive_digest,
            "archive_bytes": len(raw), "producer_receipt_sha256": digest(producer_raw)}))


def numeric_archive_size(value):
    return type(value) is int and 0 < value <= MAX_TRANSFER


def verify_received(api, identity, artifact_id, archive_digest, work, output):
    """Only reopen an original ZIP receipt from the positively retired producer phase."""
    outer = work / "producer"
    root = outer / "delivery"
    producer_raw = (root / PRODUCER_RECEIPT).read_bytes()
    transfer_raw = (work / ORIGINAL_RECEIPT).read_bytes()
    transfer = runtime.read_json(transfer_raw)
    require(transfer_raw == canonical(transfer)
            and numeric_archive_size(transfer.get("archive_bytes"))
            and transfer == {"identity": identity, "id": artifact_id, "archive_sha256": archive_digest,
                             "archive_bytes": transfer.get("archive_bytes"),
                             "producer_receipt_sha256": digest(producer_raw)},
            "Studio retired producer transfer identity differs")
    producer = runtime.read_json(producer_raw)
    archive = verify_producer(producer, identity, root)
    require(set(runtime.ordinary_tree(outer)) == {"studio-dependency-audit.json", "delivery/" + PRODUCER_RECEIPT,
                          "delivery/" + CHECKSUM, "delivery/" + archive.name},
            "unexpected Studio producer transfer members after retirement")
    with delivery.phase("independent-source-and-pe-readback"):
        sources = delivery.source_selection(delivery.ROOT, delivery.tracked_sources())
        install = work / "verified-install"
        manifest = delivery.verify_zip(archive, install, identity, sources)
        require(manifest["role"] == runtime.MAIN_ROLE
                and sha(install / runtime.MANIFEST) == producer["manifest_sha256"],
                "foreign Studio main manifest")
        audit = runtime.read_json((outer / "studio-dependency-audit.json").read_bytes())
        require(audit["identity"] == identity and audit["status"] == "complete"
                and audit["failure"] is None and audit["passes"][-1] == manifest["build"]["pe_dependency_closure"]
                and audit["app_local_redist"] == manifest["build"]["app_local_redist"],
                "producer dependency audit differs")
    with delivery.phase("independent-pinned-upstream-readback"):
        # No Windows runner caches or copied compiler/toolchain are trusted.
        require(not os.environ.get("NW01_DOWNLOAD_CACHE"), "independent verifier cannot use producer cache")
        upstream = work / "upstream"
        acquisition_work = work / "acquisition"
        delivery.acquire(upstream, acquisition_work)
        acquisition = runtime.read_json((acquisition_work / "acquisition.json").read_bytes())
        verify_external(install, manifest, sources, upstream, acquisition)
    main_fresh(api, identity)
    require(delivery.main_identity() == identity, "verifier checkout changed")
    result = {
        "schema": 1, "role": VERIFIED_ROLE, "identity": identity,
        "archive": archive.name, "archive_sha256": producer["archive_sha256"],
        "archive_bytes": producer["archive_bytes"], "manifest_sha256": producer["manifest_sha256"],
        "producer_artifact": {"id": artifact_id, "sha256": archive_digest,
                              "receipt_sha256": digest(producer_raw)},
        "verification": {"source_members": len(sources),
                         "upstream_members": len(runtime.ordinary_tree(upstream)),
                         "pe_images": len(manifest["build"]["pe_dependency_closure"]["images"]),
                         "pe_import_edges": len(manifest["build"]["pe_dependency_closure"]["imports"]),
                         "upstream_reacquired": True, "executed_archive_code": False,
                         "physical_gpu_preview": False},
    }
    output.mkdir(parents=True, exist_ok=False)
    delivery.write_new(output / archive.name, archive.read_bytes())
    delivery.write_new(output / CHECKSUM, (root / CHECKSUM).read_bytes())
    delivery.write_new(output / VERIFIED_RECEIPT, canonical(result))
    return verify_receipt(result, identity, output)


def verify_receipt(receipt, identity, directory):
    runtime.validate_identity(identity, runtime.MAIN_ROLE)
    require(isinstance(receipt, dict) and set(receipt) == {
        "schema", "role", "identity", "archive", "archive_sha256", "archive_bytes",
        "manifest_sha256", "producer_artifact", "verification",
    } and receipt["schema"] == 1 and receipt["role"] == VERIFIED_ROLE
            and receipt["identity"] == identity and hex64(receipt["archive_sha256"])
            and hex64(receipt["manifest_sha256"])
            and receipt["archive"] == asset_name(identity, receipt["archive_sha256"])
            and type(receipt["archive_bytes"]) is int and 0 < receipt["archive_bytes"] <= MAX_TRANSFER,
            "foreign verified Studio receipt")
    transfer = receipt["producer_artifact"]
    require(set(transfer) == {"id", "sha256", "receipt_sha256"} and number(transfer["id"])
            and hex64(transfer["sha256"]) and hex64(transfer["receipt_sha256"]),
            "foreign producer artifact evidence")
    verification = receipt["verification"]
    require(set(verification) == {"source_members", "upstream_members", "pe_images", "pe_import_edges",
                                  "upstream_reacquired", "executed_archive_code", "physical_gpu_preview"}
            and all(number(verification[key]) for key in (
                "source_members", "upstream_members", "pe_images", "pe_import_edges"))
            and verification["upstream_reacquired"] is True
            and verification["executed_archive_code"] is False
            and verification["physical_gpu_preview"] is False, "foreign Studio verification claim")
    if directory is not None:
        archive = directory / receipt["archive"]
        require(set(runtime.ordinary_tree(directory)) == {receipt["archive"], CHECKSUM, VERIFIED_RECEIPT}
                and archive.stat().st_size == receipt["archive_bytes"]
                and sha(archive) == receipt["archive_sha256"], "verified transfer bytes differ")
        require((directory / CHECKSUM).read_bytes() == (
            receipt["archive_sha256"] + "  " + receipt["archive"] + "\n").encode("ascii"),
            "verified transfer checksum differs")
    return receipt

def cli():
    started = time.monotonic()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-id", type=int, required=True)
    parser.add_argument("--artifact-digest", required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--owned-stage", choices=("receive", "verify"), help=argparse.SUPPRESS)
    parser.add_argument("--owned-cutoff", type=float, help=argparse.SUPPRESS)
    args = parser.parse_args()
    require(os.environ.get("GITHUB_ACTIONS") == "true", "Studio delivery requires hosted Actions")
    token = os.environ.pop("GITHUB_TOKEN", "")
    require(token, "missing read-only Actions token")
    work, output = args.work.absolute(), args.output.absolute()
    if args.owned_stage is not None:
        require_owned_cutoff(args.owned_cutoff)
        identity = delivery.main_identity()
        if args.owned_stage == "receive":
            receive_main(GitHub(token), identity, args.artifact_id, args.artifact_digest, work)
        else:
            result = verify_received(GitHub(token), identity, args.artifact_id,
                                     args.artifact_digest, work, output)
            print(canonical(result).decode("utf-8"), flush=True)
        return
    workspace = Path(os.environ["GITHUB_WORKSPACE"])
    require(args.owned_cutoff is None and workspace.is_absolute()
            and workspace.resolve(strict=True) == workspace and workspace == Path.cwd()
            and output == workspace / "build" / "studio-verified"
            and not output.exists() and not output.is_symlink()
            and not work.exists() and not work.is_symlink()
            and work.parent.is_dir() and work.parent.resolve() == work.parent,
            "Studio requires the exact fresh workspace output and an ordinary work parent")
    # Checkout does not create build/. Admit only this immediate child of the
    # trusted workspace, rejecting symlinks, non-directories and output reuse.
    try:
        output.parent.mkdir(mode=0o700)
    except FileExistsError:
        pass
    require(output.parent.is_dir() and not output.parent.is_symlink()
            and output.parent.resolve(strict=True) == output.parent
            and not output.exists() and not output.is_symlink(),
            "Studio build parent is not an ordinary workspace directory or output changed")
    scratch = Path(tempfile.mkdtemp(prefix=".studio-verified-", dir=output.parent)).resolve()
    work_root = Path(tempfile.mkdtemp(prefix=".studio-work-", dir=work.parent)).resolve()
    staged, received = scratch / "final", work_root / "receipt"
    worker = [sys.executable, "-u", str(Path(__file__).resolve()), "--artifact-id", str(args.artifact_id),
              "--artifact-digest", args.artifact_digest, "--work", str(received), "--output", str(staged)]
    # Sequential phases under the same wall clock, never nested owners.
    # An unconfirmed worker on failure leaves only private quarantined roots.
    own_transfer("studio/original-upload", worker + ["--owned-stage", "receive"], Path.cwd(),
                 "GITHUB_TOKEN", token, hard_end=started + TRANSFER_SECONDS)
    own_transfer("studio/independent-readback", worker + ["--owned-stage", "verify"], Path.cwd(),
                 "GITHUB_TOKEN", token, hard_end=started + VERIFY_JOB_SECONDS)
    require(not output.exists() and not output.is_symlink() and staged.is_dir()
            and staged.resolve() == staged, "Studio verified output changed before promotion")
    staged.rename(output)
    shutil.rmtree(scratch)
    shutil.rmtree(work_root)


if __name__ == "__main__":
    cli()
