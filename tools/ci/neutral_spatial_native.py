"""Mandatory neutral 64x48 spatial filter execution; not Bunt qualification."""
from __future__ import annotations

import argparse
from contextlib import nullcontext
from functools import partial
import json
import os
from pathlib import Path
import re
import shutil
import sys
import time

import bunt_raster_native as native
import bunt_raster_spatial as spatial
from common_reader_transfer import spatial_identity
import runner_budget

ROOT = native.ROOT
COMMAND_SECONDS = 600
CAPTURE_SECONDS = 120
FRAME_BUDGET = 4
ROLE = "neutral-spatial-native.v1"


def execute(args, receipt):
    repo = ROOT.resolve()
    out = args.output.resolve()
    native.need(sys.platform == "win32", "actual Windows D3D12 execution required")
    plan = json.loads(os.environ["PLAN"])
    revision = native.git(repo, "rev-parse", "HEAD")
    tree = native.git(repo, "rev-parse", "HEAD^{tree}")
    expected = spatial_identity(plan)
    native.need(re.fullmatch(r"[0-9a-f]{40}", args.expected_revision) and
                revision == args.expected_revision == expected["revision"] and tree == expected["tree"],
                "neutral spatial source or tree differs from selected plan")
    receipt.update(expected)
    neutral_files = [spatial.FIXTURES + "/" + name for name in
                     ("neutral-off.nwgraph", "neutral-filter-a.nwgraph", "neutral-filter-b.nwgraph",
                      "neutral-recipe.json", "provenance.json")]
    roots = ("CMakeLists.txt", "CMakePresets.json", "src/player", "src/package", "src/studio",
             "src/graph", "fixtures/nw04_package_player", "tools", "schemas", "cmake", "shaders",
             *neutral_files)
    native.need(not native.git(repo, "diff", "--name-only", "HEAD", "--", *roots),
                "tracked native inputs changed")
    closure = {p: native.digest(repo / p) for p in native.git(repo, "ls-files", "--", *roots).splitlines()}
    native.need(set(neutral_files) <= closure.keys(), "missing tracked neutral spatial source")
    native.save(out / "source-files.json", closure)
    receipt["source_files_sha256"] = native.digest(out / "source-files.json")
    native.phase(receipt, "toolchain")
    identity = native.toolchain(repo, args.bootstrap_provenance.resolve(), args.dxc.resolve(), revision)
    native.save(out / "toolchain.json", identity)
    shutil.copyfile(args.bootstrap_provenance, out / "bootstrap-provenance.json")
    receipt["toolchain_sha256"] = native.digest(out / "toolchain.json")
    receipt["bootstrap_sha256"] = native.digest(out / "bootstrap-provenance.json")
    native.phase(receipt, "reader-build")
    runtime = args.runtime_build.resolve()
    slots = runner_budget.build_slots()
    reader = native.build_reader(repo, runtime, out, identity, build_slots=slots)
    receipt["reader_build_slots"] = slots
    receipt["reader"] = {"path": str(reader), "sha256": native.digest(reader),
                         "observer": "PackagePlayer.readbackPresentedOutput",
                         "runtime_headers": {name: native.digest(runtime / "shaders/generated" / name)
                             for name in ("compute_fixture_dxil.h", "display_fixture_dxil.h")}}
    native.phase(receipt, "compile")
    sys.path[:0] = [str(repo / "tools")]
    import nwp_package as nwp
    import nw03_compiler as compiler

    use_shared_digest = any(plan.get(role) is True for role in (
        "retained_geometry_pair", "retained_groups_pair", "point_shadow_pair", "retained_sampling_pair"))
    digest_scope = (compiler._verified_nw02_executable(runtime / "nw_graph_cli.exe", runtime)
                    if use_shared_digest else nullcontext())
    with digest_scope as helper:
        command = native.command
        if helper is not None:
            path, sha = helper
            receipt["digest_helper"] = {"path": str(path), "sha256": sha}
            command = partial(command, env={**os.environ, "NW_CI_SHARED_DIGEST_HELPER": str(path),
                              "NW_CI_SHARED_DIGEST_SHA256": sha, "NW_CI_SHARED_DIGEST_SOURCE": revision})
        packages = spatial.compile_packages(repo, out, closure, args.dxc.resolve(), command,
                                            receipt, neutral_only=True)
    receipt["packages"] = []
    for name, path in packages.items():
        model = nwp.decode_package(path.read_bytes())
        receipt["packages"].append({"name": name, "file": path.name, "sha256": native.digest(path),
                                    "flags": model.flags, "shader_records": len(model.shaders),
                                    "capability_dxc_version": model.capability.toolchain_dxc_version})
    native.phase(receipt, "native-capture")
    deadline = time.monotonic() + native.remaining(CAPTURE_SECONDS)
    result = receipt["spatial"] = {"semantic_frames": {}}
    # Both downstream roles require independently observed WARP evidence.
    capture = partial(native.capture_session, warp_only=(
        plan.get("point_shadow_pair") is True or plan.get("neutral_two_light_reload") is True))
    readbacks = spatial.observe_neutral(reader, packages, out, receipt, deadline, capture,
                                       result, {}, frame_budget=FRAME_BUDGET)
    native.need(time.monotonic() <= deadline, "neutral capture phase exceeded budget")
    native.phase(receipt, "independent-negative")
    result["independent"] = spatial.reject_stale_neutral_output(out, readbacks)
    native.need(receipt["frames_submitted"] == receipt["frames_captured"] == FRAME_BUDGET and
                len(receipt["sessions"]) == 3, "incomplete neutral spatial witness")
    for row in receipt["packages"]:
        native.need(native.digest(out / row["file"]) == row["sha256"], "compiled package changed")
    native.need(native.digest(reader) == receipt["reader"]["sha256"], "reader changed")
    native.remaining(COMMAND_SECONDS)
    receipt["status"] = "passed"
    native.phase(receipt, "complete")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime-build", type=Path, required=True)
    parser.add_argument("--dxc", type=Path, required=True)
    parser.add_argument("--bootstrap-provenance", type=Path, required=True)
    parser.add_argument("--expected-revision", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    args.output = args.output.absolute()
    native.need(args.output.resolve() == args.output and not args.output.exists(), "fresh ordinary evidence output required")
    args.output.mkdir(parents=True)
    started = time.monotonic()
    native._command_deadline = started + COMMAND_SECONDS - native.CLEANUP_SECONDS
    receipt = {"format": "nodewerk.neutral-spatial-native", "version": 1, "role": ROLE,
               "status": "stopped", "phase": "eligibility", "_phase_started": started,
               "width": spatial.WIDTH, "height": spatial.HEIGHT, "frame_budget": FRAME_BUDGET,
               "command_timeout_seconds": COMMAND_SECONDS, "native_timeout_seconds": CAPTURE_SECONDS,
               "frames_submitted": 0, "frames_captured": 0, "sessions": [],
               "scope": "neutral filter off/A-to-B hot reload/B cold; no authored demo or physical claim"}
    try:
        execute(args, receipt)
    except Exception as exc:
        receipt["status"] = "stopped"
        receipt["reason"] = str(exc)
        print("Neutral spatial stopped: " + str(exc), file=sys.stderr, flush=True)
    finally:
        native.phase(receipt, receipt["phase"])
        receipt.pop("_phase_started", None)
        receipt["elapsed_seconds"] = round(time.monotonic() - started, 6)
        if receipt["elapsed_seconds"] > COMMAND_SECONDS:
            receipt["status"] = "stopped"
            receipt.setdefault("reason", "neutral spatial deadline exceeded including cleanup")
        native.save(args.output / "receipt.json", receipt)
    print(json.dumps({key: receipt[key] for key in ("status", "phase", "frames_submitted", "frames_captured",
                                                    "elapsed_seconds")}), flush=True)
    return 0 if receipt["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
