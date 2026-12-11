"""Four bounded channels15@2 captures through the existing Bunt/Theta reader.

Three ordinary color captures test initialization, in-place reload and cold
equality. The fourth replaces only the final output shader to expose selected
BWSquare packed level-0 texels. No product producer or retained renderer is
replaced, and the diagnostic package is never a shipping artifact.
"""
from __future__ import annotations

import argparse
from dataclasses import replace
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import struct
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import nw03_compiler as compiler
import nw06_raster as raster
import nwp_package as nwp
import bunt_raster_native as host
from theta_raster_witness import eligible_reader

FIXTURES = ROOT / "fixtures/graphs/channels15"
WIDTH, HEIGHT, TICK = 64, 64, 0
FRAME_BYTES = WIDTH * HEIGHT * 16
FRAME_BUDGET = 4
COMMAND_SECONDS = 360
CLEANUP_SECONDS = host.CLEANUP_SECONDS
SOURCES = ("neutral-colors", "neutral-colors-edited", "bwsquare-producer-source")
PROOF_INPUTS = frozenset({
    "fixtures/graphs/channels15/neutral-colors.nwgraph",
    "fixtures/graphs/channels15/neutral-colors-edited.nwgraph",
    "fixtures/graphs/channels15/bwsquare-producer-source.nwgraph",
    "fixtures/graphs/channels15/legacy-route-control.nwgraph",
    "fixtures/graphs/channels15/source-spec.json",
})


def need(condition, message):
    if not condition:
        raise ValueError("channels15 witness: " + message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def selected(plan):
    return plan["groups"]["core"] is True and (
        bool(plan["release_samples"].get("theta")) or bool(PROOF_INPUTS.intersection(plan["paths"])))


def remaining(deadline, limit=COMMAND_SECONDS):
    seconds = min(limit, deadline - time.monotonic())
    need(seconds > 0, "shared work deadline exhausted; cleanup reserve retained")
    return seconds


def codes(raw):
    need(len(raw) == FRAME_BYTES, "incomplete 64x64 RGBA32F frame")
    result = []
    for rgba in struct.iter_unpack("<4f", raw):
        need(all(math.isfinite(value) and 0 <= value <= 1 for value in rgba) and rgba[3] == 1,
             "nonfinite, out-of-range or nonopaque output")
        result.append(tuple(round(value * 255) for value in rgba))
    return result


def check_neutral(raw, spec, *, edited=False):
    pixels = codes(raw)
    observed = []
    for index, row in enumerate(spec["neutral"]["interior_rois"]):
        expected = tuple(spec["neutral"]["edited_first_rgba8"] if edited and index == 0 else row["rgba8"])
        x0, y0, x1, y1 = row["bounds"]
        actual = {pixels[x + WIDTH * y] for y in range(y0, y1) for x in range(x0, x1)}
        need(actual == {expected}, f"{'edited' if edited else 'original'} color region {index} differs: {sorted(actual)}")
        observed.append(list(expected))
    x, y = spec["neutral"]["base_pixel"]
    base = pixels[x + WIDTH * y]
    need(base == tuple(spec["neutral"]["base_rgba8"]), "uncovered base color differs")
    return {"interior_rgba8": observed, "base_rgba8": list(base)}


def check_probe(raw, spec):
    pixels = codes(raw)
    observed = []
    controls = spec["bitmap"]["native_level0_controls"]
    need(len(controls) == 16, "expected the sixteen frozen level-0 controls")
    for index, row in enumerate(controls):
        # Check an 8x8 interior in each 16-pixel cell, including the recorded
        # center, without depending on the display-window boundary.
        cx, cy = row["probe_pixel"]
        need((cx, cy) == (8 + 16 * (index % 4), 8 + 16 * (index // 4)), "probe cell order differs")
        actual = {pixels[x + WIDTH * y] for y in range(cy - 4, cy + 4) for x in range(cx - 4, cx + 4)}
        expected = tuple(row["rgba8"])
        need(actual == {expected}, f"BWSquare level-0 texel {row['x']},{row['y']} differs: {sorted(actual)}")
        observed.append({"texel": [row["x"], row["y"]], "rgba8": list(expected)})
    return observed


def check_reload(before, hot, cold):
    need(len(before) == len(hot) == len(cold) == FRAME_BYTES, "reload comparison has an incomplete frame")
    need(before != cold, "color edit produced the original presented image")
    need(hot == cold, "in-place edited reload differs from cold edited load")
    return {"bytes_compared": FRAME_BYTES, "original_sha256": sha(before),
            "reloaded_sha256": sha(hot), "cold_sha256": sha(cold)}


def check_source_package(document, model, report):
    """Reconstruct the normal source program with its exact compiled role bytes."""
    need(report.get("format") == "nw06-build-report" and report.get("version") == 1,
         "ordinary compiler report is missing")
    source = report["source_graph"]
    need(source.get("semantic_digest_test_identity") is False and
         re.fullmatch(r"sha256:v1:[0-9a-f]{64}", source.get("canonical_semantic_digest", "")),
         "ordinary source lacks native canonical identity")
    rows = report["fixture"]["shaders"]
    need(len(rows) == len(model.shaders), "ordinary shader report is incomplete")
    compiled = []
    for row, record in zip(rows, model.shaders, strict=True):
        need(row["shader_id"] == record.shader_id and row["blob_sha256"] == sha(record.blob),
             "ordinary shader report differs from package bytes")
        compiled.append({**row, "blob": record.blob})
    rebuilt = raster.build_package(document, compiled, (WIDTH, HEIGHT),
                                   semantic_digest=source["semantic_digest"], allow_test_payloads=False)
    need(model.flags == 1 and nwp.encode_package(rebuilt) == nwp.encode_package(model),
         "ordinary source reconstruction differs from its compiled package")
    need(report["package"]["release"] is True and
         report["package"]["sha256"] == sha(nwp.encode_package(model)), "ordinary package hash differs")
    return raster.lower_program(document)


def check_edit(original, edited, before_program, after_program):
    for field in ("resources", "parameters", "root_signatures", "initialization", "frame"):
        need(getattr(original, field) == getattr(edited, field), "color edit changed allocation/table/dispatch program")
    need(len(original.shaders) == len(edited.shaders) == len(before_program.shaders) == len(after_program.shaders),
         "color edit changed shader count")
    source_changes, byte_changes = [], []
    for a, b, sa, sb in zip(original.shaders, edited.shaders, before_program.shaders, after_program.shaders, strict=True):
        need(replace(b, blob=a.blob) == a, "color edit changed shader binding metadata")
        if sa.generated.hlsl != sb.generated.hlsl:
            source_changes.append((a.shader_id, a.entry_point))
        if a.blob != b.blob:
            byte_changes.append((a.shader_id, a.entry_point))
    need(len(source_changes) == 1 and source_changes[0][1] == "RasterWorkCS" and byte_changes == source_changes,
         "color edit must change exactly its actual work shader")
    dispatches = sum(row.opcode == "init.dispatch" for row in edited.initialization)
    need(dispatches > 1, "missing full multipart initialization bank")
    return dispatches


def probe_source(spec):
    controls = spec["bitmap"]["native_level0_controls"]
    need(len(controls) == 16 and spec["bitmap"]["recipe"]["width"] == 1024,
         "unexpected source probe geometry")
    points = ",".join(f"uint2({row['x']}u,{row['y']}u)" for row in controls)
    return f"""// Diagnostic only: ordinary image3 level 0; source producers are unchanged.
Buffer<uint> Mask0:register(t1);
RWByteAddressBuffer Output:register(u0);
static const uint2 Points[16]={{{points}}};
[numthreads(8,8,1)]
void RasterOutputCS(uint3 thread:SV_DispatchThreadID){{
    uint2 pixel=thread.xy;if(any(pixel>=64u))return;
    uint2 texel=Points[pixel.x/16u+4u*(pixel.y/16u)];
    uint packed=Mask0[texel.x+1024u*texel.y];
    float4 rgba=float4((packed>>uint4(0,8,16,24))&255u)/255.0;
    Output.Store4(16u*(pixel.x+64u*pixel.y),asuint(rgba));
}}
"""


def replace_output(original, program, blob, hlsl):
    need(program.shaders[-1].generated.entry_point == "RasterOutputCS" and
         original.shaders[-1].entry_point == "RasterOutputCS", "source final output role differs")
    records = [*original.shaders[:-1], replace(original.shaders[-1], blob=blob)]
    need(records[-1].blob != original.shaders[-1].blob, "probe did not replace final output bytecode")
    delta = {"diagnostic_only": True, "role": original.shaders[-1].shader_id,
             "entry_point": "RasterOutputCS", "ordinary_package_sha256": sha(nwp.encode_package(original)),
             "ordinary_hlsl_sha256": program.shaders[-1].generated.hlsl_sha256,
             "ordinary_dxil_sha256": sha(original.shaders[-1].blob),
             "probe_hlsl_sha256": sha(hlsl.encode()), "probe_dxil_sha256": sha(blob),
             "unchanged_producer_shader_ids": [s.shader_id for s in original.shaders[:-1]]}
    cap = replace(original.capability, compiler_fingerprint="sha256:v1:" + sha(nwp.canonical_json_bytes(delta)))
    cap = replace(cap, profile_fingerprint=cap.computed_profile_fingerprint())
    result = replace(original, shaders=records, capability=cap)
    # Everything except that final bytecode and its explicit identity remains
    # the ordinary source package, including every INIT shader and dispatch.
    need(replace(result, shaders=original.shaders, capability=original.capability) == original,
         "probe changed nonshader package data")
    return result, delta


def build_probe(original, program, spec, out, dxc, deadline):
    text = probe_source(spec)
    source, binary = out / "bwsquare-level0-probe.hlsl", out / "bwsquare-level0-probe.dxil"
    source.write_bytes(text.encode("utf-8"))
    # Same pinned compiler and ordinary flags; invoke through the existing
    # bounded command runner so compilation consumes the shared deadline.
    host.command([dxc, "-T", "cs_6_0", "-E", "RasterOutputCS", "-HV", "2021", "-O2",
                  "-Qstrip_reflect", "-Qstrip_debug", "-Fo", binary.name, source.name],
                 cwd=out, log=out / "probe-compile.log", timeout=remaining(deadline))
    blob = binary.read_bytes()
    validation = compiler.validate_dxil_container(blob, allow_test_container=False, reject_debug_reflection=True)
    need(validation["shader_model"] == "cs_6_0" and not validation.get("is_test_container"), "invalid real probe DXIL")
    model, delta = replace_output(original, program, blob, text)
    payload = nwp.encode_package(model)
    nwp.decode_package(payload, allow_dev=False)
    path = out / "bwsquare-level0-probe.nwp"
    path.write_bytes(payload)
    delta["probe_package_sha256"] = sha(payload)
    return path, delta


def observe(reader, original, edited, probe, dispatches, out, receipt, deadline, spec):
    receipt["phase"] = "ordinary source and in-place color edit"
    def semantic_frame(tick, path):
        need(tick == TICK, "unexpected capture tick")
        remaining(deadline)
        if path.parent.name == "level0":
            measured = check_probe(path.read_bytes(), spec)
        else:
            measured = check_neutral(path.read_bytes(), spec, edited=path.name != "before-edit.rgba32f")
        receipt.setdefault("semantic_controls", {})[path.relative_to(out).as_posix()] = measured
    def capture(package, name, reload=None):
        remaining(deadline)
        folder = out / name
        host.capture_session(reader, package, (TICK, TICK) if reload else (TICK,), folder, receipt, deadline,
                             extent=(WIDTH, HEIGHT), frame_budget=FRAME_BUDGET, reload_after_first=reload,
                             validation=True, observe_native_failure=True, on_frame=semantic_frame)
        remaining(deadline)
        return folder / "tick_0.rgba32f"
    hot = capture(original, "source", (edited, dispatches))
    before = hot.with_name("before-edit.rgba32f")
    receipt["phase"] = "cold edited comparison"
    cold = capture(edited, "cold-edit")
    receipt["edited_comparison"] = check_reload(before.read_bytes(), hot.read_bytes(), cold.read_bytes())
    receipt["phase"] = "BWSquare level-0 capture"
    capture(probe, "level0")
    need(receipt["frames_submitted"] == receipt["frames_captured"] == FRAME_BUDGET and len(receipt["sessions"]) == 3,
         "incomplete four-capture, three-session witness")


def run(args, receipt, deadline):
    need(sys.platform == "win32", "requires the Windows D3D12 presented-output reader")
    revision = host.git(ROOT, "rev-parse", "HEAD")
    tree = host.git(ROOT, "rev-parse", "HEAD^{tree}")
    need(re.fullmatch(r"[0-9a-f]{40}", args.revision) and args.revision == revision,
         "requested revision differs from checkout")
    plan = json.loads(os.environ["PLAN"])
    need(plan["revision"] == revision and plan["tree"] == tree and selected(plan) and
         plan["jobs"]["windows-native-proofs"] is True,
         "checked plan does not select this exact source and native owner")
    need(all(re.fullmatch(r"[1-9][0-9]*", str(receipt[key])) for key in ("run_id", "run_attempt")),
         "missing run/attempt identity")
    need(not host.git(ROOT, "diff", "--name-only", "HEAD", "--", "src", "tools", "schemas", "cmake", "shaders",
                      "CMakeLists.txt", "CMakePresets.json", "fixtures/graphs/channels15"),
         "tracked engine or source inputs differ from the qualified checkout")
    reader, info = eligible_reader(args.reader_receipt, revision, tree, args.dxc)
    receipt.update(revision=revision, tree=tree, plan_id=plan["id"], shared_raster_status=info["status"],
                   reader_sha256=host.digest(reader), dxc_sha256=host.digest(args.dxc),
                   reader_receipt_sha256=host.digest(args.reader_receipt), toolchain_sha256=info["toolchain_sha256"])
    for name in ("toolchain.json", "bootstrap-provenance.json"):
        shutil.copyfile(args.reader_receipt.parent / name, args.out / name)
    shutil.copyfile(args.reader_receipt, args.out / "reader-build-receipt.json")
    spec_path = FIXTURES / "source-spec.json"
    spec = json.loads(spec_path.read_bytes())
    shutil.copyfile(spec_path, args.out / spec_path.name)
    receipt["source_spec_sha256"] = host.digest(spec_path)
    if "adapter" in info:
        receipt["adapter"] = info["adapter"]
    receipt["phase"] = "ordinary compile and source reconstruction"
    compiled = []
    receipt["ordinary_sources"] = []
    for name in SOURCES:
        remaining(deadline)
        source = args.out / (name + ".nwgraph")
        shutil.copyfile(FIXTURES / source.name, source)
        document = compiler.load_graph(source)
        expected = spec["bitmap" if name == "bwsquare-producer-source" else "neutral"]["recipe"]
        authored = json.loads(document.nodes["pattern"].params["recipe"][0])
        if name == "neutral-colors-edited":
            expected = json.loads(json.dumps(expected))
            expected["branches"][0]["rectangles"][0]["rgba8"] = spec["neutral"]["edited_first_rgba8"]
        need(authored == expected and document.nodes["pattern"].version == "2.0.0",
             "ordinary source differs from the frozen recipe")
        package, report = source.with_suffix(".nwp"), args.out / (name + "-compile.json")
        host.command([sys.executable, ROOT / "tools/nodewerkc.py", "compile-package", source, package,
                      "--dxc", args.dxc, "--report", report], cwd=ROOT, log=args.out / (name + "-compile.log"),
                     timeout=remaining(deadline))
        model = nwp.decode_package(package.read_bytes(), allow_dev=False)
        build = json.loads(report.read_bytes())
        program = check_source_package(document, model, build)
        receipt["ordinary_sources"].append({"source": source.name, "source_sha256": host.digest(source),
                                            "package": package.name, "package_sha256": host.digest(package),
                                            "report_sha256": host.digest(report),
                                            "canonical_semantic_digest": build["source_graph"]["canonical_semantic_digest"]})
        compiled.append((package, model, program))
    (original, initial_model, initial_program), (edited, edited_model, edited_program), (_, bw_model, bw_program) = compiled
    dispatches = check_edit(initial_model, edited_model, initial_program, edited_program)
    receipt["expected_reload_dispatches"] = dispatches
    receipt["phase"] = "bounded final-output probe compile"
    probe, receipt["diagnostic_delta"] = build_probe(bw_model, bw_program, spec, args.out, args.dxc, deadline)
    observe(reader, original, edited, probe, dispatches, args.out, receipt, deadline, spec)
    need(host.digest(args.dxc) == receipt["dxc_sha256"] and host.digest(spec_path) == receipt["source_spec_sha256"],
         "compiler or independent source specification changed")
    receipt["capture_bytes"] = FRAME_BUDGET * FRAME_BYTES
    receipt["adapter_meaning"] = ("Windows D3D12 software raster semantics; no physical/performance claim"
                                  if receipt["adapter"]["adapter_is_software"] else
                                  "Observed Windows D3D12 adapter; no performance claim")
    receipt["phase"] = "complete"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reader-receipt", type=Path, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--dxc", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    args.out = args.out.resolve()
    args.dxc = args.dxc.resolve()
    args.reader_receipt = args.reader_receipt.resolve()
    args.out.mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    deadline = started + COMMAND_SECONDS - CLEANUP_SECONDS
    old_deadline, host._command_deadline = host._command_deadline, deadline
    receipt = {"format": "nodewerk.multipart-raster-witness.v1", "scope": "channels15-v2-stage-a",
               "extent": [WIDTH, HEIGHT], "tick": TICK, "frame_budget": FRAME_BUDGET,
               "phase": "reader eligibility", "sessions": [], "frames_submitted": 0, "frames_captured": 0,
               "run_id": os.environ.get("GITHUB_RUN_ID"), "run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT"),
               "requested_revision": args.revision, "status": "stopped",
               "budget_seconds": {"total": COMMAND_SECONDS, "cleanup_reserve": CLEANUP_SECONDS}}
    try:
        run(args, receipt, deadline)
        remaining(deadline)
        receipt["status"] = "passed"
    except Exception as exc:
        receipt["reason"] = str(exc)
        receipt["first_failure"] = {"phase": receipt["phase"], "reason": str(exc),
                                    "frames_submitted": receipt["frames_submitted"],
                                    "frames_captured": receipt["frames_captured"]}
    finally:
        host._command_deadline = old_deadline
        receipt["elapsed_seconds"] = round(time.monotonic() - started, 6)
        if receipt["elapsed_seconds"] > COMMAND_SECONDS:
            receipt["status"] = "stopped"
            receipt.setdefault("reason", "shared command deadline exceeded including cleanup")
        host.save(args.out / "receipt.json", receipt)
    print(json.dumps({key: receipt.get(key) for key in ("status", "phase", "reason", "frames_submitted", "frames_captured")}))
    return int(receipt["status"] != "passed")


if __name__ == "__main__":
    raise SystemExit(main())
