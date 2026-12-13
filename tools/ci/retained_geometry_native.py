"""Run or independently verify the neutral retained geometry pair."""

import argparse
import json
import math
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile

import bunt_raster_native as native
import common_reader_transfer as reader_proof
import debris_retained_geometry as pair
from debris_retained_geometry import ref, require
import product_plan as pp
import rebind_package
from production_distribution import object_json


SPATIAL_FILES = (*reader_proof.FILES, reader_proof.OBJECTS, "bootstrap-provenance.json")
ARM_FILES = ("receipt.json", "source.nwgraph", "oracle.json", "build.json", "geometry.nwp",
             *ref.INIT_FILES, *(name for i, tick in enumerate(ref.TICKS) for name in
             (f"pose_{i}.bin", f"frame_{i}_tick_{tick}.rgba32f", f"frame_{i}_stats.json")))
COUNTS = {"builds_started": 1, "sessions_started": 1, "frames_submitted": 4,
          "frames_captured": 4, "frames_checked": 4, "capture_bytes": 97008}


def identity(plan):
    require(plan.get("retained_geometry_pair") is True and plan.get("hosted_render_policy") == "bounded-v1",
            "plan does not select bounded retained geometry")
    return reader_proof.spatial_identity(plan)


def require_hash(value):
    require(isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value),
            "malformed evidence digest")
    return value


def bounded_file(path, limit=1024**2):
    require(path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= limit,
            f"missing, linked or oversized evidence member: {path.name}")
    return path.read_bytes()


def binding(spatial, receipt, tools, expected):
    require(native.digest(spatial / "bootstrap-provenance.json") ==
            receipt["bootstrap_sha256"] == tools["bootstrap_sha256"],
            "neutral spatial bootstrap differs")
    bootstrap = object_json(bounded_file(spatial / "bootstrap-provenance.json"))
    require(bootstrap["source_commit"] == expected["revision"] and bootstrap["schema_version"] == "1",
            "neutral spatial bootstrap belongs to another checkout")
    tool_specs = {"dxc": tools["files"]["dxc.exe"], "nw02": receipt["digest_helper"],
                  "reader": {key: receipt["reader"][key] for key in ("path", "sha256")}}
    for locations in tool_specs.values():
        require(set(locations) == {"path", "sha256"} and bool(locations["path"]), "invalid bound tool")
        require_hash(locations["sha256"])
    return {**expected, "spatial_receipt_sha256": native.digest(spatial / "receipt.json"),
            "bootstrap_sha256": receipt["bootstrap_sha256"], "toolchain_sha256": receipt["toolchain_sha256"],
            "tools": tool_specs}


def build(out, spatial, dxc, plan):
    expected = identity(plan)
    require(sys.platform == "win32", "actual Windows D3D12 execution required")
    require(out.resolve() == out and not out.exists(), "fresh ordinary evidence output required")
    reader = spatial.parent / (spatial.name + "-reader-build") / reader_proof.READER
    observation, toolchain = reader_proof.validate_observed_reader(spatial, reader, expected)
    bound = binding(spatial, observation, toolchain, expected)
    require(Path(bound["tools"]["reader"]["path"]).resolve() == reader
            and Path(bound["tools"]["dxc"]["path"]).resolve() == dxc.resolve(),
            "reader or DXC is outside the completed spatial observation")
    pair.verify_tools(bound["tools"])
    out.mkdir(parents=True)
    scratch = out / "run"
    scratch.mkdir()
    receipt = {"role": pp.RETAINED_GEOMETRY_ROLE, "status": "fail", **expected}
    print("START neutral retained geometry literal/recipe pair (300 s)", flush=True)
    try:
        pair.run_pair(None, reader, scratch, receipt, observed_binding=bound)
        bundle = out / "evidence"
        bundle.mkdir()
        shutil.copyfile(scratch / "observation.json", bundle / "observation.json")
        proof = bundle / "spatial"
        proof.mkdir()
        for name in SPATIAL_FILES:
            if name != reader_proof.OBJECTS:
                shutil.copyfile(spatial / name, proof / name)
        sources = object_json(bounded_file(proof / "source-files.json"))
        (proof / reader_proof.OBJECTS).write_bytes(pair.encoded(reader_proof.source_objects(sources)))
        for mode in ("literal", "recipe"):
            (bundle / mode).mkdir()
            for name in ARM_FILES:
                shutil.copyfile(scratch / mode / name, bundle / mode / name)
        print("END neutral retained geometry: two retired WARP sessions, eight reviewed frames", flush=True)
    except Exception as error:
        print(f"FAIL neutral retained geometry: {error}", file=sys.stderr, flush=True)
        raise


def checked_bytes(path, expected, length=None):
    raw = bounded_file(path)
    require(pair.digest(raw) == require_hash(expected) and (length is None or len(raw) == length),
            f"wrong retained evidence bytes: {path.name}")
    return raw


def elapsed(seconds, maximum, *, allow_zero=False):
    return (type(seconds) in (int, float) and math.isfinite(seconds)
            and 0 <= seconds <= maximum and (allow_zero or seconds > 0))


def verify_stages(record):
    stages = ("setup and source admission", "ready and INIT readback",
              *(f"frame {i} tick {tick}" for i, tick in enumerate(ref.TICKS)), "normal shutdown")
    limits = (30, 60, 10, 10, 10, 10, 10)
    require([(row["name"], row["limit_seconds"]) for row in record["stages"]] ==
            list(zip(stages, limits, strict=True))
            and all(elapsed(row["elapsed_seconds"], row["limit_seconds"], allow_zero=True)
                    for row in record["stages"])
            and sum(row["elapsed_seconds"] for row in record["stages"]) <= record["elapsed_before_seal_seconds"],
            "retained stage deadlines differ")


def verify_arm(folder, mode, record, document, oracle, bound, work, calibration=None):
    require({path.name for path in folder.iterdir()} == set(ARM_FILES), "wrong arm member inventory")
    internal = object_json(checked_bytes(folder / "receipt.json", record["receipt_sha256"]))
    require(internal == {k: v for k, v in record.items() if k not in ("elapsed_seconds", "receipt_sha256")}
            and record["status"] == "pass" and record["mode"] == mode and record["bindings"] == bound
            and all(record[k] == v for k, v in COUNTS.items())
            and elapsed(record["elapsed_seconds"], pair.ARM_SECONDS)
            and elapsed(record["elapsed_before_seal_seconds"], record["elapsed_seconds"]),
            "failed, foreign or incomplete retained arm")
    require(record.get("calibration_sha256") == calibration
            and record["fixture_sha256"] == ref.FIXTURE_SHA256, "wrong retained fixture or literal calibration")
    require(checked_bytes(folder / "source.nwgraph", record["source_sha256"]) ==
            ref.source_text(document, mode), "retained graph differs from independent source")
    require(checked_bytes(folder / "oracle.json", record["oracle_sha256"]) == pair.encoded(oracle),
            "retained oracle differs from independent equations")
    package = checked_bytes(folder / "geometry.nwp", record["package_sha256"])
    model, schedule = pair.admitted_package(package, mode)
    require(record["schedule"] == json.loads(pair.encoded(schedule)), "retained schedule receipt differs")
    report = object_json(checked_bytes(folder / "build.json", record["build_report_sha256"]))
    source = rebind_package.rebind_raster(folder / "source.nwgraph", package, work / (mode + ".nwp"))
    require(source["canonical_semantic_digest"] == record["source_semantic_digest"] ==
            report["source_graph"]["canonical_semantic_digest"]
            and source["semantic_digest_test_identity"] is False
            and report["source_graph"]["semantic_digest_test_identity"] is False,
            "retained package source identity differs from independent lowering")
    verify_stages(record)
    adapter = verify_frames(folder, record, oracle)
    return package, model, adapter


def verify_frames(folder, record, oracle):
    events = record["events"]
    require(len(events) == 7 and [json.loads(line) for line in record["event_lines"]] == events,
            "retained native event inventory differs")
    adapter = pair.adapter_identity(events[0], record["package_sha256"], "ready")
    require(record["adapter"] == adapter and events[1] == {"event": "retained-init", "ok": True},
            "retained INIT not acknowledged on the queried WARP adapter")
    require(set(record["init_roles"]) == set(ref.INIT_FILES), "retained INIT readback inventory differs")
    for name, length in ref.INIT_FILES.items():
        row = record["init_roles"][name]
        require(row["bytes"] == length and row["checked"] is True, "incomplete retained INIT role")
        ref.compare_init(name, checked_bytes(folder / name, row["sha256"], length), oracle)
    frames = []
    for i, (tick, capture, event) in enumerate(zip(ref.TICKS, record["captures"], events[2:-1], strict=True)):
        names = (f"pose_{i}.bin", f"frame_{i}_tick_{tick}.rgba32f", f"frame_{i}_stats.json")
        require((capture["pose"], capture["image"], capture["stats"]) == names
                and capture["tick"] == tick and capture["checked"] is True and capture["adapter"] == adapter
                and (capture["pose_bytes"], capture["image_bytes"]) == (ref.POSE_BYTES, ref.IMAGE_BYTES)
                and event == {"event": "rendered", "ok": True, "tick": tick,
                              "capture": True, "stats": True, "exit_code": 0},
                "wrong retained frame structure or event")
        pose = checked_bytes(folder / names[0], capture["pose_sha256"], ref.POSE_BYTES)
        image = checked_bytes(folder / names[1], capture["image_sha256"], ref.IMAGE_BYTES)
        stats = object_json(checked_bytes(folder / names[2], capture["stats_sha256"]))
        ref.compare_pose(pose, oracle["frames"][i])
        pair.check_image(image)
        require(pair.adapter_identity(stats, record["package_sha256"], None) == adapter
                and stats["fence_retired"] is True and stats["session_renders"] == stats["frames_rendered"] == i + 1
                and (stats["width"], stats["height"]) == ref.EXTENT
                and stats["post_initialization_allocation_violation"] is False,
                "retained frame did not retire on the queried WARP adapter")
        frames.append((pose, image))
    require(frames[0] == frames[-1] and events[-1] ==
            {"event": "shutdown", "ok": True, "fence_retired": True, "session_renders": len(ref.TICKS)},
            "retained tick-zero re-entry or shutdown retirement differs")
    return adapter


def verify(bundle, plan):
    expected = identity(plan)
    require({p.name for p in bundle.iterdir()} ==
            {"observation.json", "literal", "recipe", "spatial", "ci-payload.json"}, "wrong retained payload inventory")
    spatial = bundle / "spatial"
    require({p.name for p in spatial.iterdir()} == set(SPATIAL_FILES), "wrong spatial provenance inventory")
    spatial_receipt, tools = reader_proof.validate_spatial_provenance(spatial, expected, verify_sources=False)
    sources = object_json(bounded_file(spatial / "source-files.json"))
    require(object_json(bounded_file(spatial / reader_proof.OBJECTS)) == reader_proof.source_objects(sources),
            "retained reader source Git objects differ")
    bound = binding(spatial, spatial_receipt, tools, expected)
    receipt = object_json(bounded_file(bundle / "observation.json"))
    require(all(receipt.get(k) == v for k, v in expected.items()) and
            receipt["role"] == pp.RETAINED_GEOMETRY_ROLE and receipt["status"] == "pass", "foreign or failed retained pair")
    observation = receipt["geometry_pair"]
    require(observation["status"] == "pass" and observation["deadline_seconds"] == pair.PAIR_SECONDS
            and elapsed(observation["elapsed_before_seal_seconds"], pair.PAIR_SECONDS)
            and observation["arms_started"] == 2 and observation["bindings"] == bound
            and all(observation[k] == 2 * v for k, v in COUNTS.items())
            and set(observation["arms"]) == {"literal", "recipe"}, "incomplete retained pair")
    literal, recipe = (observation["arms"][mode] for mode in ("literal", "recipe"))
    require(observation["calibration_sha256"] == literal["receipt_sha256"] and
            literal["elapsed_seconds"] + recipe["elapsed_seconds"] <= observation["elapsed_before_seal_seconds"],
            "retained calibration order or pair accounting differs")
    document = ref.neutral_document()
    oracle = ref.make_reference(document)
    with tempfile.TemporaryDirectory(prefix="retained-geometry-verify-") as raw_work:
        work = Path(raw_work)
        legacy, _, legacy_adapter = verify_arm(bundle / "literal", "literal", literal, document, oracle, bound, work)
        _, selected, recipe_adapter = verify_arm(bundle / "recipe", "recipe", recipe, document, oracle, bound, work,
                                                 literal["receipt_sha256"])
    require(legacy_adapter == recipe_adapter, "retained pair executed on different WARP adapters")
    pair._matched_schedules(legacy, selected)
    require(recipe["package_negative_controls"] == pair.malformed_controls(selected),
            "retained package negative controls differ")
    print("Verified exact native retained geometry source, WARP readback, and fence retirement.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("build", "verify"))
    parser.add_argument("directory", type=Path)
    parser.add_argument("--spatial", type=Path)
    parser.add_argument("--dxc", type=Path)
    args = parser.parse_args()
    plan = json.loads(os.environ["PLAN"])
    pp.check(plan)
    if args.mode == "build":
        if args.spatial is None or args.dxc is None:
            parser.error("build requires --spatial and --dxc")
        build(args.directory.absolute(), args.spatial.resolve(), args.dxc, plan)
    else:
        verify(args.directory, plan)


if __name__ == "__main__":
    main()
