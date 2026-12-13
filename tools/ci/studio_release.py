"""NW-57 trusted main delivery/verification primitives; no candidate execution.

Run on the integrated source in the existing Production Demos workflow.
All transfers are bounded, authenticated and tied to the exact run attempt.
The independent verifier never executes binaries/scripts from the archive.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import urllib.error
import urllib.parse
import urllib.request
import zipfile

import studio_distribution as delivery

runtime = delivery.runtime
require = runtime.require
sha = runtime.sha
canonical = delivery.canonical_json
SOURCE_REPO = "Bateriusz/nodewerk"
STORAGE_REPO = "Bateriusz/nodewerk-studio-downloads"
VERIFIED_ROLE = "nw57.studio-verified-main.v1"
MAX_TRANSFER = 512 * 1024**2
PRODUCER_RECEIPT = "studio-main-receipt.json"
VERIFIED_RECEIPT = "studio-verified-receipt.json"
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

    def request(self, url, *, method="GET", body=None, accept="application/vnd.github+json",
                content_type="application/json", limit=8 * 1024**2, missing=False, public=False):
        parsed = urllib.parse.urlsplit(url)
        require(parsed.scheme == "https" and parsed.hostname in {
            "api.github.com", "uploads.github.com", "github.com", "raw.githubusercontent.com",
        } and not parsed.username and not parsed.password and not parsed.port, "foreign GitHub endpoint")
        headers = {"Accept": accept, "User-Agent": "nodewerk-nw57-studio",
                   "X-GitHub-Api-Version": "2026-03-10"}
        if self.token and not public:
            require(parsed.hostname in {"api.github.com", "uploads.github.com"}, "token outside GitHub API")
            headers["Authorization"] = "Bearer " + self.token
        if body is not None:
            headers["Content-Type"] = content_type
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=60) as response:
                raw = response.read(limit + 1)
        except urllib.error.HTTPError as error:
            if missing and error.code == 404:
                return None
            # Never include request headers, tokens or signed redirect URLs.
            raise RuntimeError(f"GitHub {method} {parsed.path}: HTTP {error.code}") from None
        require(len(raw) <= limit, "oversized GitHub response")
        return raw

    def json(self, path, *, method="GET", body=None, missing=False):
        require((path.startswith("/repos/") or path in ("/graphql", "/installation/repositories?per_page=100"))
                and not path.startswith("//"), "unexpected GitHub API path")
        raw = self.request("https://api.github.com" + path, method=method,
                           body=None if body is None else canonical(body), missing=missing)
        return None if raw is None else runtime.read_json(raw)

    def require_installation_scope(self, repository):
        require(repository in {SOURCE_REPO, STORAGE_REPO}, "foreign App scope")
        row = self.json("/installation/repositories?per_page=100")
        require(row["total_count"] == 1 and len(row["repositories"]) == 1
                and row["repositories"][0]["full_name"] == repository,
                "Studio App token installation repository scope differs")

    def upload(self, release_id, name, raw):
        require(number(release_id) and runtime.safe_name(name).name == name
                and 0 < len(raw) <= MAX_TRANSFER, "invalid release upload")
        path = f"https://uploads.github.com/repos/{STORAGE_REPO}/releases/{release_id}/assets?"
        raw_response = self.request(path + urllib.parse.urlencode({"name": name}), method="POST",
                                    body=raw, content_type="application/octet-stream")
        return runtime.read_json(raw_response)

    def asset_bytes(self, release_asset_id, expected_size):
        require(number(release_asset_id) and type(expected_size) is int and 0 < expected_size <= MAX_TRANSFER,
                "invalid release asset identity")
        return self.request(f"https://api.github.com/repos/{STORAGE_REPO}/releases/assets/{release_asset_id}",
                            accept="application/octet-stream", limit=expected_size)

    def public_bytes(self, url, size):
        return self.request(url, accept="application/octet-stream", limit=size, public=True)


def main_fresh(api, identity):
    runtime.validate_identity(identity, runtime.MAIN_ROLE)
    require(identity["repository"] == SOURCE_REPO, "foreign Studio release repository")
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
    require(stage in {"build", "verify"} and number(artifact_id) and hex64(archive_digest),
            "invalid Studio transfer request")
    runtime.validate_identity(identity, runtime.MAIN_ROLE)
    require(identity["repository"] == SOURCE_REPO, "foreign Studio transfer repository")
    base = f"/repos/{SOURCE_REPO}/actions"
    run_id = int(identity["run_id"])
    attempt = int(identity["run_attempt"])
    run = api.json(f"{base}/runs/{run_id}/attempts/{attempt}")
    require(run["id"] == run_id and run["run_attempt"] == attempt
            and run["head_sha"] == identity["source_sha"] and run["head_branch"] == "main"
            and run["event"] == "push" and run["path"] == ".github/workflows/production.yml"
            and run["repository"]["full_name"] == SOURCE_REPO
            and run["head_repository"]["full_name"] == SOURCE_REPO,
            "foreign Studio production run or attempt")
    jobs = []
    for page in range(1, 21):
        current = api.json(f"{base}/runs/{run_id}/attempts/{attempt}/jobs?per_page=100&page={page}")
        require(type(current["total_count"]) is int and 0 < current["total_count"] <= 2000,
                "invalid exact Studio job inventory")
        jobs.extend(current["jobs"])
        if len(current["jobs"]) < 100:
            break
    require(len(jobs) == current["total_count"] and len({j["id"] for j in jobs}) == len(jobs),
            "incomplete or aliased exact Studio job inventory")
    matches = [j for j in jobs if j["name"] == "studio-" + stage]
    require(len(matches) == 1 and matches[0]["conclusion"] == "success"
            and matches[0]["status"] == "completed" and matches[0]["run_id"] == run_id
            and matches[0]["head_sha"] == identity["source_sha"]
            and matches[0]["run_attempt"] == attempt, "Studio producing job did not succeed in this attempt")
    artifact = api.json(f"{base}/artifacts/{artifact_id}")
    name = f"studio-{stage}-{identity['source_sha']}-{run_id}-{attempt}"
    require(artifact["id"] == artifact_id and artifact["name"] == name
            and artifact.get("expired") is False
            and artifact["digest"] == "sha256:" + archive_digest
            and artifact["workflow_run"]["id"] == run_id
            and artifact["workflow_run"]["head_sha"] == identity["source_sha"]
            and type(artifact["size_in_bytes"]) is int and 0 < artifact["size_in_bytes"] <= MAX_TRANSFER,
            "foreign, expired or changed Studio Actions artifact")
    raw = api.request(f"https://api.github.com{base}/artifacts/{artifact_id}/zip",
                      accept="application/octet-stream", limit=MAX_TRANSFER)
    require(len(raw) == artifact["size_in_bytes"] and digest(raw) == archive_digest,
            "Studio transfer byte count/digest differs")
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


def verify_main(api, identity, artifact_id, archive_digest, work, output):
    main_fresh(api, identity)
    work.mkdir(parents=True, exist_ok=False)
    with delivery.phase("independent-producer-transfer"):
        raw = run_artifact(api, identity, artifact_id, archive_digest, stage="build")
        outer = work / "producer"
        names = extract_transfer(raw, outer)
        root = outer / "delivery"
        producer_raw = (root / PRODUCER_RECEIPT).read_bytes()
        producer = runtime.read_json(producer_raw)
        archive = verify_producer(producer, identity, root)
        require(names == {"studio-dependency-audit.json", "delivery/" + PRODUCER_RECEIPT,
                          "delivery/" + CHECKSUM, "delivery/" + archive.name},
                "unexpected Studio producer transfer members")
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
    return result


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
