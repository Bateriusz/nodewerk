"""Offline replay of a separately authenticated, explicit Windows material observation."""
from __future__ import annotations

import argparse
from dataclasses import replace
from pathlib import Path
import re
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import debris_material_source as source
import debris_retained_geometry as guard
import development
import nwp_package as nwp
import raster_shader_verify
import retained_sampling_artifact as archive
import retained_sampling_native as native
import solid_surface_shader_verify
from retained_sampling_shader_verify import compare_role, expected_key, require


PR = 226
REPOSITORY = "Bateriusz/nodewerk"
ROLE = "explicit-retained-sampling.v1"
SELECTOR = "tests/test_nw06_retained_sampled_recipe_source.py::test_material_receiver_windows"
SOURCE_REF = "refs/heads/dot/nw211-neutral-retained-sampling-controls"
SECONDS = 900


def checked_metadata(metadata, artifact, expected, digest):
    name = f"focused-tests-{PR}-{expected['source_sha']}-{expected['run_attempt']}"
    run = metadata.get("workflow_run", {})
    require(archive.ID.fullmatch(artifact) and archive.DIGEST.fullmatch(digest)
            and str(metadata.get("id")) == artifact and metadata.get("name") == name
            and metadata.get("digest") == "sha256:" + digest and metadata.get("expired") is False
            and str(run.get("id")) == expected["run_id"] and run.get("head_sha") == expected["source_sha"],
            "artifact identity, service digest or exact run differs")
    size = metadata.get("size_in_bytes")
    require(type(size) is int and 0 < size <= 128 * 1024**2, "focused archive size exceeds its bound")
    return size


def reject_black_program(models, replay, deadline):
    """Substitute the already checked black receiver program only in a private NWP."""
    receiver, roles = models["receiver"]
    black, _ = models["receiver-black"]
    original, code = next((row, code) for row, code in native.role_slots(receiver, roles) if row.shader_id == 828)
    donor, = [row for row in black.shaders if row.shader_id == 828]
    require(donor.entry_point == "RetainedImageWorkCS" and donor.blob != original.blob
            and replace(donor, blob=original.blob) == original, "black WorkCS is not a same-type donor")
    selected = [donor if row.shader_id == 828 else row for row in receiver.shaders]
    raw = nwp.encode_package(replace(receiver, shaders=selected))
    changed = nwp.decode_package(raw, allow_dev=False)
    require(replace(changed, shaders=receiver.shaders) == receiver and changed.shaders == selected
            and nwp.encode_package(changed) == raw, "private donor changed CAP or other records")
    row, = [r for r in changed.shaders if r.shader_id == 828]
    try:
        deadline.call("reject the same-entry donor under the actual program comparator", compare_role, replay, code, row)
    except ValueError as exc:
        require(str(exc) == "raster shader replay: sealed RetainedImageWorkCS differs from independently compiled program",
                f"wrong rejection of valid donor: {exc}")
    else:
        raise ValueError("sampled geometry replay: accepted a valid foreign WorkCS")
    return {"slot": 828, "original": guard.digest(original.blob), "black": guard.digest(donor.blob),
            "private_nwp": guard.digest(raw), "compiler_fingerprint": changed.capability.compiler_fingerprint,
            "status": "valid-container-rejected-by-source"}


def replay_programs(models, deadline, linux_archive):
    require(set(models) == set(source.ARMS), "missing explicit material arm")
    cache, records = {}, {}
    with solid_surface_shader_verify.SolidSurfaceReplay(archive=linux_archive, expires=deadline.expires) as tooling:
        replay = raster_shader_verify.RasterShaderReplay(tooling)
        for arm in source.ARMS:
            print("START independent Linux material program verification " + arm, flush=True)
            checked = []
            model, roles = models[arm]
            require(len(roles) == 220, "incomplete retained source program")
            for row, code in native.role_slots(model, roles):
                ordinal = cache.setdefault(expected_key(code), len(cache))
                comparison = deadline.call("verify actual Windows slot " + str(row.shader_id),
                                           compare_role, replay, code, row)
                checked.append(dict(slot=row.shader_id, root=row.root_signature_id, entry=code.entry_point,
                                    target=code.target, family=code.family, group=list(code.thread_group),
                                    expected_program=ordinal, hlsl_sha256=code.hlsl_sha256, **comparison))
            records[arm] = checked
            print(f"END independent Linux material program verification {arm} slots={len(checked)}", flush=True)
        metrics = tooling.metrics()
        require(len(cache) == metrics["distinct_compiles"] == 143 and metrics["matched_slots"] == 880,
                "fresh Linux expected program or actual Windows slot count differs")
        negative = reject_black_program(models, replay, deadline)
        final = tooling.metrics()
        require(final["distinct_compiles"] == 143 and final["matched_slots"] == 880,
                "private donor did not use the previously verified expectation")
    return dict(metrics=final, roles=records, negative=negative)


def receive(options, scratch, deadline):
    import retained_sampling_focused as focused

    require(sys.platform == "linux" and archive.ID.fullmatch(options.run) and archive.ID.fullmatch(options.attempt)
            and re.fullmatch("[0-9a-f]{40}", options.base) and re.fullmatch("[0-9a-f]{40}", options.head)
            and development.git(ROOT, "rev-parse", "HEAD") == options.head, "wrong platform or checkout")
    expected = dict(repository=REPOSITORY, base_sha=options.base, pr_number=PR, run_id=options.run,
                    run_attempt=options.attempt, source_sha=options.head, head_sha=options.head,
                    source_ref=SOURCE_REF, tree=development.git(ROOT, "rev-parse", "HEAD^{tree}"))
    metadata = native.json_file(options.metadata)
    size = checked_metadata(metadata, options.artifact, expected, options.digest)
    local = scratch / "checked.zip"
    with options.zip.open("rb") as stream:
        archive.verified_zip(stream, local, options.digest, size, deadline)
    extract = scratch / "focused"
    archive.extract(local, extract, deadline, max_files=448, max_size=256*1024**2)
    receipt = extract / "focused-receipt.json"
    directory = extract / "evidence" / "retained-sampled-material"
    envelope = native.json_file(receipt)
    require(set(extract.iterdir()) == {receipt, directory.parent} and set(directory.parent.iterdir()) == {directory}
            and envelope["requested"] == [SELECTOR] and envelope["collected"] == [SELECTOR]
            and all(envelope["identity"].get(k) == value for k,value in expected.items()),
            "unexpected focused evidence, identity or selectors")
    request = {k:expected[k] for k in ("repository","pr_number","base_sha","run_id","run_attempt")}
    work = scratch / "readback"
    work.mkdir()
    models = deadline.call("read authenticated evidence and reassemble all four arms",
                           focused.verify_evidence, directory, receipt, request, work, deadline)
    checked = replay_programs(models, deadline, options.linux_dxc_archive)
    return dict(identity=expected, role=ROLE, artifact=options.artifact, service_sha256=options.digest,
                focused_receipt_sha256=guard.digest(receipt.read_bytes()), projections=source.PROJECTIONS,
                linux_readback=checked)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("artifact", "run", "attempt", "base", "head", "digest"):
        parser.add_argument("--" + key, required=True)
    for key in ("metadata", "zip", "output"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--linux-dxc-archive", type=Path)
    options = parser.parse_args()
    options.output.mkdir(parents=True, exist_ok=False)
    start = time.monotonic()
    deadline = guard.Deadline(start + SECONDS, "material receipt verification")
    print("START explicit material archive readback", flush=True)
    try:
        with tempfile.TemporaryDirectory(prefix="material-replay-") as tmp:
            result = receive(options, Path(tmp), deadline)
        payload = guard.encoded(dict(status="passed", seconds=time.monotonic()-start, **result))
        deadline.remaining("final evidence")
        (options.output / "verified.json").write_bytes(payload)
    except Exception as exc:
        failure = dict(status="failed", stage=deadline.operation, error=str(exc),
                       artifact=options.artifact, run=options.run, attempt=options.attempt, head=options.head)
        guard.save_failure(options.output / "failure.json", failure)
        print(f"FAIL explicit material readback {deadline.operation}: {exc}", flush=True)
        raise
    print("END explicit material readback sha256=" + guard.digest(payload), flush=True)


if __name__ == "__main__":
    main()
