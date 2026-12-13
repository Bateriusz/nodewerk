"""Main-only immutable Studio release and atomic source index promotion.

No REST ref update, force, deletion, rolling release asset, candidate role or
fallback freshness contract. Requires an owner-reviewed authority attestation
in the protected main environment; that attestation is not a service probe.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import os
from pathlib import Path
import urllib.parse

import studio_release as release

runtime = release.runtime
delivery = release.delivery
require = runtime.require
canonical = release.canonical
SOURCE = release.SOURCE_REPO
STORAGE = release.STORAGE_REPO
ZERO = "0" * 40
MAIN = "refs/heads/main"
INDEX = "refs/heads/studio-downloads"
INDEX_SCHEMA = "nw57.studio-download-index.v1"
MANIFEST_SCHEMA = "nw57.studio-storage-manifest.v1"
RECEIPT = release.VERIFIED_RECEIPT
CHECKSUM = release.CHECKSUM
REF_QUERY = """
query($owner:String!, $name:String!) {
  repository(owner:$owner,name:$name) {
    id
    main:ref(qualifiedName:"refs/heads/main") { target { oid } }
    index:ref(qualifiedName:"refs/heads/studio-downloads") { target { oid } }
  }
}
"""
REF_MUTATION = """
mutation($input:UpdateRefsInput!) {
  updateRefs(input:$input) { clientMutationId }
}
"""
PROBE_CASES = {
    "wrong-main-no-op-before-oid", "correct-main-no-op-and-first-index",
    "stale-index-creation-conflict", "correct-index-fast-forward",
    "old-index-writer", "protected-main-real-change-denied",
}


def authority(raw):
    """Check the format of the reviewed owner/admin evidence gate.

    Only owner-controlled environment variables may enable actual mutation.
    This is not a replacement for live sandbox/protection tests or the
    Administration-read immutable-release setting check by the owner.
    """
    require(isinstance(raw, str) and 0 < len(raw) <= 8192, "missing NW-57 authority approval")
    row = runtime.read_json(raw)
    facts = {"main_protection_verified", "index_protection_verified",
             "environment_and_app_scopes_verified", "storage_immutability_verified",
             "redistribution_approved", "clean_host_approved", "local_preview_accepted",
             "independent_review_approved"}
    require(isinstance(row, dict) and set(row) == {
        "schema", "source", "storage", "sandbox", "probe_sha256", "probe_cases",
        "review_evidence",
    } | facts and row["schema"] == "nw57.authority-approval.v1"
            and row["source"] == SOURCE and row["storage"] == STORAGE
            and isinstance(row["sandbox"], str)
            and row["sandbox"].startswith(SOURCE.split("/")[0] + "/")
            and row["sandbox"].endswith("-nw57-sandbox")
            and release.hex64(row["probe_sha256"])
            and isinstance(row["probe_cases"], list)
            and len(row["probe_cases"]) == len(PROBE_CASES)
            and set(row["probe_cases"]) == PROBE_CASES
            and isinstance(row["review_evidence"], str)
            and row["review_evidence"].startswith("https://github.com/" + SOURCE + "/")
            and all(row[name] is True for name in facts), "incomplete NW-57 authority approval")
    return row


def rest(repo, suffix):
    require(repo in {SOURCE, STORAGE}, "foreign publication repository")
    return f"/repos/{repo}{suffix}"


def refs(api):
    owner, name = SOURCE.split("/")
    answer = api.json("/graphql", method="POST",
                      body={"query": REF_QUERY, "variables": {"owner": owner, "name": name}})
    require(not answer.get("errors") and answer.get("data", {}).get("repository"),
            "cannot authenticate protected Studio refs")
    row = answer["data"]["repository"]
    main = row["main"]["target"]["oid"]
    index = ZERO if row["index"] is None else row["index"]["target"]["oid"]
    require(isinstance(row["id"], str) and row["id"] and release.hex40(main)
            and release.hex40(index) and main != ZERO, "invalid protected Studio ref OIDs")
    return row["id"], main, index


def atomic_input(repository_id, source, previous, following):
    require(isinstance(repository_id, str) and repository_id
            and all(release.hex40(v) for v in (source, previous, following))
            and source != ZERO and following != ZERO and following != previous,
            "invalid Studio CAS")
    return {"repositoryId": repository_id, "clientMutationId": "studio-" + following,
            "refUpdates": [
                {"name": MAIN, "beforeOid": source, "afterOid": source, "force": False},
                {"name": INDEX, "beforeOid": previous, "afterOid": following, "force": False},
            ]}


def atomic_promote(api, repository_id, source, previous, following):
    data = atomic_input(repository_id, source, previous, following)
    answer = api.json("/graphql", method="POST",
                      body={"query": REF_MUTATION, "variables": {"input": data}})
    require(not answer.get("errors") and
            (answer.get("data", {}).get("updateRefs") or {}).get("clientMutationId") == data["clientMutationId"],
            "atomic protected-main/index update rejected; no fallback")


def content_tree(api, repo, commit_sha, expected):
    require(release.hex40(commit_sha), "invalid manifest/index commit")
    commit = api.json(rest(repo, f"/git/commits/{commit_sha}"))
    require(commit["sha"] == commit_sha and release.hex40(commit["tree"]["sha"]),
            "foreign manifest/index commit")
    tree = api.json(rest(repo, "/git/trees/" + commit["tree"]["sha"]))
    rows = tree["tree"]
    require(not tree.get("truncated") and len(rows) == len(expected)
            and {r["path"] for r in rows} == set(expected), "foreign manifest/index tree")
    result = {}
    for row in rows:
        require(row["mode"] == "100644" and row["type"] == "blob" and release.hex40(row["sha"]),
                "foreign manifest/index blob")
        blob = api.json(rest(repo, "/git/blobs/" + row["sha"]))
        require(blob["encoding"] == "base64" and blob["sha"] == row["sha"],
                "foreign manifest/index blob response")
        raw = base64.b64decode("".join(blob["content"].split()), validate=True)
        require(len(raw) <= 1024**2 and len(raw) == blob["size"]
                and hashlib.sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest() == row["sha"],
                "manifest/index blob identity differs")
        result[row["path"]] = raw
    return result, commit


def create_commit(api, repo, files, parent, message):
    require(parent == ZERO or release.hex40(parent), "invalid manifest/index parent")
    tree = api.json(rest(repo, "/git/trees"), method="POST", body={"tree": [
        {"path": name, "mode": "100644", "type": "blob", "content": raw.decode("utf-8")}
        for name, raw in sorted(files.items())
    ]})
    require(release.hex40(tree["sha"]), "foreign created tree")
    commit = api.json(rest(repo, "/git/commits"), method="POST", body={
        "message": message, "tree": tree["sha"], "parents": [] if parent == ZERO else [parent],
    })
    sha = commit["sha"]
    actual, record = content_tree(api, repo, sha, files)
    require(actual == files and [p["sha"] for p in record["parents"]] ==
            ([] if parent == ZERO else [parent]), "created manifest/index commit differs")
    return sha


def tag_name(receipt):
    return "studio-" + receipt["identity"]["source_sha"] + "-" + receipt["archive_sha256"]


def storage_manifest(receipt, receipt_raw):
    return {"schema": MANIFEST_SCHEMA, "identity": receipt["identity"],
            "archive": receipt["archive"], "archive_sha256": receipt["archive_sha256"],
            "archive_bytes": receipt["archive_bytes"], "verified_receipt_sha256": release.digest(receipt_raw)}


def tag_ref(api, tag):
    parts = tag.split("-")
    require(len(parts) == 3 and parts[0] == "studio" and release.hex40(parts[1])
            and release.hex64(parts[2]), "foreign Studio release tag")
    row = api.json(rest(STORAGE, "/git/ref/tags/" + tag), missing=True)
    if row is None:
        return None
    require(row["ref"] == "refs/tags/" + tag and row["object"]["type"] == "commit"
            and release.hex40(row["object"]["sha"]), "foreign immutable Studio tag")
    return row["object"]["sha"]


def storage_commit(api, receipt, receipt_raw):
    repo = api.json(rest(STORAGE, ""))
    require(repo["full_name"] == STORAGE and repo.get("private") is False
            and repo.get("visibility") == "public" and repo["default_branch"] == "main",
            "release storage must be the dedicated public data repository")
    tag = tag_name(receipt)
    files = {"studio-release.json": canonical(storage_manifest(receipt, receipt_raw))}
    existing = tag_ref(api, tag)
    if existing is None:
        base = api.json(rest(STORAGE, "/commits/main"))["sha"]
        require(release.hex40(base), "storage repository must have initialized main")
        commit = create_commit(api, STORAGE, files, base, "Bind verified Nodewerk Studio " + tag)
        try:
            api.json(rest(STORAGE, "/git/refs"), method="POST",
                     body={"ref": "refs/tags/" + tag, "sha": commit})
        except (RuntimeError, OSError):
            # Creation response may have been lost. Only accept exact readback.
            pass
        existing = tag_ref(api, tag)
    require(existing is not None, "Studio storage tag was not created")
    actual, _ = content_tree(api, STORAGE, existing, files)
    require(actual == files, "conflicting immutable Studio storage tag")
    return existing


def release_by_tag(api, tag):
    row = api.json(rest(STORAGE, "/releases/tags/" + tag), missing=True)
    if row is not None:
        return row
    # Drafts are not necessarily returned by the tag endpoint.
    for page in range(1, 21):
        rows = api.json(rest(STORAGE, f"/releases?per_page=100&page={page}"))
        matches = [r for r in rows if r["tag_name"] == tag]
        require(len(matches) <= 1, "conflicting Studio releases")
        if matches:
            return matches[0]
        if len(rows) < 100:
            return None
    raise ValueError("storage release enumeration exceeds reviewed bound")


def expected_url(tag, name):
    return f"https://github.com/{STORAGE}/releases/download/{tag}/{name}"


def validate_release(row, tag, *, published):
    require(isinstance(row, dict) and release.number(row["id"]) and row["tag_name"] == tag
            and row["prerelease"] is False and row["draft"] is (not published)
            and (not published or row.get("immutable") is True),
            "Studio release is foreign, mutable or not in expected state")
    assets = row["assets"]
    require(isinstance(assets, list) and len({a["name"] for a in assets}) == len(assets),
            "duplicate release assets")
    return {a["name"]: a for a in assets}


def validate_asset(row, tag, name, size, digest):
    require(release.number(row["id"]) and row["name"] == name and row["state"] == "uploaded"
            and row["size"] == size and row["digest"] == "sha256:" + digest
            and row["browser_download_url"] == expected_url(tag, name),
            "release asset metadata differs: " + name)


def payloads(receipt, receipt_raw, zip_bytes):
    require(len(zip_bytes) == receipt["archive_bytes"] and release.digest(zip_bytes) == receipt["archive_sha256"],
            "verified Studio bytes changed")
    return {receipt["archive"]: zip_bytes, RECEIPT: receipt_raw,
            CHECKSUM: (receipt["archive_sha256"] + "  " + receipt["archive"] + "\n").encode("ascii")}


def check_release_assets(api, row, tag, files, *, published):
    assets = validate_release(row, tag, published=published)
    require(set(assets) == set(files), "unexpected or missing Studio release assets")
    for name, raw in files.items():
        asset = assets[name]
        validate_asset(asset, tag, name, len(raw), release.digest(raw))
        obtained = (api.public_bytes(expected_url(tag, name), len(raw)) if published
                    else api.asset_bytes(asset["id"], len(raw)))
        require(obtained == raw, "release asset download differs: " + name)
    return assets


def publish_release(api, public, receipt, receipt_raw, files, commit, *, fresh):
    tag = tag_name(receipt)
    row = release_by_tag(api, tag)
    if row is None:
        fresh()
        try:
            row = api.json(rest(STORAGE, "/releases"), method="POST", body={
                "tag_name": tag, "target_commitish": commit, "name": "Nodewerk Studio " + receipt["identity"]["source_sha"][:12],
                "body": "Verified integrated source " + receipt["identity"]["source_sha"] +
                        ". Offline package verification; physical GPU qualification is separate.",
                "draft": True, "prerelease": False, "make_latest": "false",
            })
        except (RuntimeError, OSError):
            row = release_by_tag(api, tag)
    require(row is not None and tag_ref(api, tag) == commit, "Studio draft or storage tag differs")
    if row["draft"]:
        present = validate_release(row, tag, published=False)
        require(set(present) <= set(files), "unexpected Studio draft assets; leave draft quarantined")
        for name, raw in files.items():
            fresh()
            if name in present:
                asset = present[name]
                validate_asset(asset, tag, name, len(raw), release.digest(raw))
                require(api.asset_bytes(asset["id"], len(raw)) == raw, "conflicting draft bytes: " + name)
            else:
                asset = api.upload(row["id"], name, raw)
                validate_asset(asset, tag, name, len(raw), release.digest(raw))
        row = api.json(rest(STORAGE, f"/releases/{row['id']}"))
        check_release_assets(api, row, tag, files, published=False)
        fresh()
        # Owner has confirmed immutable-releases with the Administration-read
        # endpoint separately. Publisher does not receive Administration scope.
        try:
            api.json(rest(STORAGE, f"/releases/{row['id']}"), method="PATCH",
                     body={"draft": False, "make_latest": "false"})
        except (RuntimeError, OSError):
            # An ambiguous response is resolved only by immutable public readback.
            pass
    row = public.json(rest(STORAGE, "/releases/tags/" + tag))
    assets = check_release_assets(public, row, tag, files, published=True)
    require(tag_ref(public, tag) == commit, "published Studio tag changed")
    actual, _ = content_tree(public, STORAGE, commit, {"studio-release.json"})
    require(actual["studio-release.json"] == canonical(storage_manifest(receipt, receipt_raw)),
            "published storage manifest differs")
    return row, assets


def make_index(previous, receipt, receipt_raw, commit, row, assets):
    return {"schema": INDEX_SCHEMA, "generation": 1 if previous is None else previous["generation"] + 1,
            "identity": receipt["identity"], "archive": receipt["archive"],
            "archive_sha256": receipt["archive_sha256"], "archive_bytes": receipt["archive_bytes"],
            "storage_repository": STORAGE, "storage_commit": commit,
            "release_id": row["id"], "tag": tag_name(receipt),
            "asset_id": assets[receipt["archive"]]["id"],
            "receipt_asset_id": assets[RECEIPT]["id"], "checksum_asset_id": assets[CHECKSUM]["id"],
            "verified_receipt_sha256": release.digest(receipt_raw),
            "url": expected_url(tag_name(receipt), receipt["archive"])}


def index_readme(index):
    return (f"# Nodewerk Studio downloads\n\n"
            f"[Download Nodewerk Studio for Windows x64]({index['url']})\n\n"
            f"Integrated source: \`{index['identity']['source_sha']}\`\n\n"
            f"ZIP SHA-256: \`{index['archive_sha256']}\`\n\n"
            f"Size: {index['archive_bytes']} bytes. Extract into a new directory and run "
            f"\`Launch Nodewerk Studio.cmd\`. Windows 11 x64 and a supported D3D12 GPU/driver "
            f"are required for native preview. No developer toolchain is required for launch/edit/package-host preview. "
            f"Standalone EXE generation retains the developer toolchain requirement.\n\n"
            f"CI verified the relocated GUI/compiler and exact package inventory; "
            f"each revision's physical GPU qualification is separate.\n\n"
            f"[Verification receipt]({expected_url(index['tag'], RECEIPT)}) | "
            f"[Checksums]({expected_url(index['tag'], CHECKSUM)}) | [Machine-readable index](latest.json)\n"
            ).encode("utf-8")


def validate_index(index):
    require(isinstance(index, dict) and set(index) == {
        "schema", "generation", "identity", "archive", "archive_sha256", "archive_bytes",
        "storage_repository", "storage_commit", "release_id", "tag", "asset_id",
        "receipt_asset_id", "checksum_asset_id", "verified_receipt_sha256", "url",
    } and index["schema"] == INDEX_SCHEMA and release.number(index["generation"]),
            "malformed previous Studio index")
    ident = runtime.validate_identity(index["identity"], runtime.MAIN_ROLE)
    require(ident["repository"] == SOURCE and index["storage_repository"] == STORAGE
            and release.hex40(index["storage_commit"]) and release.hex64(index["verified_receipt_sha256"])
            and release.hex64(index["archive_sha256"])
            and index["archive"] == release.asset_name(ident, index["archive_sha256"])
            and index["tag"] == tag_name(index)
            and index["url"] == expected_url(index["tag"], index["archive"])
            and type(index["archive_bytes"]) is int and 0 < index["archive_bytes"] <= release.MAX_TRANSFER
            and all(release.number(index[k]) for k in ("release_id", "asset_id", "receipt_asset_id", "checksum_asset_id"))
            and len({index[k] for k in ("asset_id", "receipt_asset_id", "checksum_asset_id")}) == 3,
            "foreign previous Studio index")
    return index


def read_index(api, oid):
    if oid == ZERO:
        return None
    files, commit = content_tree(api, SOURCE, oid, {"README.md", "latest.json"})
    index = validate_index(runtime.read_json(files["latest.json"]))
    require(files["latest.json"] == canonical(index) and files["README.md"] == index_readme(index)
            and len(commit["parents"]) == (0 if index["generation"] == 1 else 1),
            "previous Studio index differs from canonical protected contract")
    return index


def public_index(public, oid):
    row = public.json(rest(SOURCE, "/git/ref/heads/studio-downloads"))
    require(row["ref"] == INDEX and row["object"]["type"] == "commit"
            and row["object"]["sha"] == oid, "live public Studio index differs")
    return read_index(public, oid)


def verify_public_index(public, index):
    validate_index(index)
    tag = index["tag"]
    row = public.json(rest(STORAGE, "/releases/tags/" + tag))
    assets = validate_release(row, tag, published=True)
    require(row["id"] == index["release_id"] and set(assets) == {index["archive"], RECEIPT, CHECKSUM}
            and assets[index["archive"]]["id"] == index["asset_id"]
            and assets[RECEIPT]["id"] == index["receipt_asset_id"]
            and assets[CHECKSUM]["id"] == index["checksum_asset_id"],
            "public index release/asset identity changed")
    receipt_asset = assets[RECEIPT]
    require(type(receipt_asset["size"]) is int and 0 < receipt_asset["size"] <= 1024**2,
            "oversized public verification receipt")
    validate_asset(receipt_asset, tag, RECEIPT, receipt_asset["size"], index["verified_receipt_sha256"])
    receipt_raw = public.public_bytes(expected_url(tag, RECEIPT), receipt_asset["size"])
    require(len(receipt_raw) == receipt_asset["size"] and release.digest(receipt_raw) == index["verified_receipt_sha256"],
            "public verification receipt differs")
    receipt = release.verify_receipt(runtime.read_json(receipt_raw), index["identity"], None)
    require(receipt["archive"] == index["archive"] and receipt["archive_sha256"] == index["archive_sha256"]
            and receipt["archive_bytes"] == index["archive_bytes"], "public index/receipt mismatch")
    archive_asset = assets[index["archive"]]
    validate_asset(archive_asset, tag, index["archive"], index["archive_bytes"], index["archive_sha256"])
    raw = public.public_bytes(index["url"], index["archive_bytes"])
    require(len(raw) == index["archive_bytes"] and release.digest(raw) == index["archive_sha256"],
            "public Studio ZIP differs")
    checksum = (index["archive_sha256"] + "  " + index["archive"] + "\n").encode("ascii")
    validate_asset(assets[CHECKSUM], tag, CHECKSUM, len(checksum), release.digest(checksum))
    require(public.public_bytes(expected_url(tag, CHECKSUM), len(checksum)) == checksum,
            "public checksum differs")
    require(tag_ref(public, tag) == index["storage_commit"], "public Studio tag changed")
    files, _ = content_tree(public, STORAGE, index["storage_commit"], {"studio-release.json"})
    require(files["studio-release.json"] == canonical(storage_manifest(receipt, receipt_raw)),
            "public Studio storage commit differs")
    return index


def previous_policy(api, previous, identity):
    if previous is None:
        return "advance"
    old = previous["identity"]["source_sha"]
    source = identity["source_sha"]
    if old == source:
        return "same-source"
    relation = api.json(rest(SOURCE, f"/compare/{old}...{source}"))
    require(relation["status"] == "ahead" and relation["merge_base_commit"]["sha"] == old,
            "previous Studio source is not an ancestor of current main")
    return "advance"


def promote(read, index_api, storage_api, public, receipt, receipt_raw, zip_bytes):
    identity = receipt["identity"]
    release.verify_receipt(receipt, identity, None)
    require(runtime.read_json(receipt_raw) == receipt, "foreign verified receipt bytes")
    files = payloads(receipt, receipt_raw, zip_bytes)
    source = identity["source_sha"]
    def fresh():
        release.main_fresh(read, identity)
    fresh()
    repository_id, main, previous_oid = refs(index_api)
    require(main == source, "main moved before Studio publication")
    previous = read_index(index_api, previous_oid)
    if previous_policy(index_api, previous, identity) == "same-source":
        require(public_index(public, previous_oid) == previous, "live public Studio index differs")
        verify_public_index(public, previous)
        require(refs(index_api)[2] == previous_oid, "Studio index superseded during idempotent readback")
        print("Studio first verified pointer retained for this source; new ZIP not substituted.", flush=True)
        return previous
    with delivery.phase("immutable-release"):
        fresh()
        commit = storage_commit(storage_api, receipt, receipt_raw)
        row, assets = publish_release(storage_api, public, receipt, receipt_raw, files, commit, fresh=fresh)
    index = validate_index(make_index(previous, receipt, receipt_raw, commit, row, assets))
    # All public bytes were verified above before creating or moving the index.
    with delivery.phase("atomic-index-promotion"):
        fresh()
        actual_repository, actual_main, actual_previous = refs(index_api)
        require((actual_repository, actual_main, actual_previous) == (repository_id, source, previous_oid),
                "Studio refs changed before CAS; no stale promotion")
        following = create_commit(index_api, SOURCE, {"README.md": index_readme(index), "latest.json": canonical(index)},
                                  previous_oid, "Publish verified Studio " + source)
        try:
            atomic_promote(index_api, repository_id, source, previous_oid, following)
        except (RuntimeError, OSError, ValueError):
            # A network failure or rejected CAS may still have installed our
            # exact commit, or another valid writer may have won. Never retry
            # a stale parent or weaken atomicity.
            pass
        actual_repository, actual_main, actual_index = refs(index_api)
        require(actual_repository == repository_id and actual_index != ZERO, "Studio index promotion not observed")
        winner = read_index(index_api, actual_index)
        if actual_index == following:
            require(winner == index, "installed Studio index differs")
        else:
            require(winner["identity"]["source_sha"] == source,
                    "Studio CAS lost or main advanced; existing index retained")
        # Public API readback of the exact winning index commit and all assets.
        require(public_index(public, actual_index) == winner, "public Studio index differs")
        verify_public_index(public, winner)
        require(refs(index_api)[2] == actual_index, "Studio index superseded during public readback")
        return winner


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("verify", "publish"):
        p = sub.add_parser(command)
        p.add_argument("--artifact-id", type=int, required=True)
        p.add_argument("--artifact-digest", required=True)
        p.add_argument("--work", type=Path, required=True)
        if command == "verify":
            p.add_argument("--output", type=Path, required=True)
        else:
            p.add_argument("--receipt-digest", required=True)
    args = parser.parse_args()
    require(os.environ.get("GITHUB_ACTIONS") == "true", "Studio delivery requires hosted Actions")
    identity = delivery.main_identity()
    read_token = os.environ.get("GITHUB_TOKEN")
    require(read_token, "missing read-only Actions token")
    read = release.GitHub(read_token)
    if args.command == "verify":
        result = release.verify_main(read, identity, args.artifact_id, args.artifact_digest,
                                     args.work.resolve(), args.output.resolve())
        print(canonical(result).decode("utf-8"), flush=True)
        return
    authority(os.environ.get("NW57_STUDIO_AUTHORITY_RECEIPT"))
    require(os.environ.get("NW57_STUDIO_PUBLICATION_ENABLED") == "true", "Studio publication not enabled")
    index_token, storage_token = os.environ.get("NW57_INDEX_TOKEN"), os.environ.get("NW57_STORAGE_TOKEN")
    require(index_token and storage_token and len({read_token, index_token, storage_token}) == 3,
            "missing separate scoped Studio credentials")
    raw = release.run_artifact(read, identity, args.artifact_id, args.artifact_digest, stage="verify")
    directory = args.work.resolve()
    release.extract_transfer(raw, directory)
    receipt_raw = (directory / RECEIPT).read_bytes()
    require(release.hex64(args.receipt_digest) and release.digest(receipt_raw) == args.receipt_digest,
            "independent verifier receipt transfer differs")
    receipt = release.verify_receipt(runtime.read_json(receipt_raw), identity, directory)
    index_api, storage_api = release.GitHub(index_token), release.GitHub(storage_token)
    index_api.require_installation_scope(SOURCE)
    storage_api.require_installation_scope(STORAGE)
    winner = promote(read, index_api, storage_api, release.GitHub(), receipt, receipt_raw,
                     (directory / receipt["archive"]).read_bytes())
    print(canonical(winner).decode("utf-8"), flush=True)
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as summary:
        print(f"[Verified Studio download]({winner['url']})", file=summary)
        print(f"Source: {winner['identity']['source_sha']}; SHA-256: {winner['archive_sha256']}", file=summary)


if __name__ == "__main__":
    cli()
