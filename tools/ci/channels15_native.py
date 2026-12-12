"""Sixteen bounded channels15 captures through the existing Bunt/Theta reader.

Three ordinary color captures test initialization, in-place reload and cold
equality. The fourth replaces only the final output shader to expose selected
BWSquare packed level-0 texels. No product producer or retained renderer is
replaced, and the diagnostic package is never a shipping artifact.
Four further ordinary RDL3 captures check static lit consumers, edit/reload,
source15 mip sampling and the six-cube BWSquare source assembly.
Five ordinary RDL5 captures then check finite affine motion, shadows/normals,
the shared source clock and an exact A/B/A seek in two existing-reader sessions.
Three source6 neutral captures append independent light/shadow policy, full
INIT replay on hot reload and exact cold equality. The old 13-frame prefix is retained.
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
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import nw03_compiler as compiler
import nw06_raster as raster
import nw06_retained as retained
import nwp_package as nwp
import bunt_raster_native as host
import native_phase_progress as progress
from nw55_phase_budget import (CumulativePhaseBudget, CHANNELS15_PHASE_SECONDS, command_limit,
                               require_command_time, publish_candidate_receipt, lane_mode, window)
from theta_raster_witness import eligible_reader

FIXTURES = ROOT / "fixtures/graphs/channels15"
WIDTH, HEIGHT, TICK = 64, 64, 0
FRAME_BYTES = WIDTH * HEIGHT * 16
FRAME_BUDGET = 13
TOTAL_FRAME_BUDGET = 16
COMMAND_SECONDS = 360
CLEANUP_SECONDS = host.CLEANUP_SECONDS
SOURCES = ("neutral-colors", "neutral-colors-edited", "bwsquare-producer-source")
STATIC_SOURCES = ("neutral-static-lit", "neutral-static-lit-edited", "bwsquare-static-source")
STATIC_NEUTRAL_EXTENT = (96, 96)
STATIC_SOURCE_EXTENT = (256, 192)
MOTION_SOURCES = ("neutral-motion-lit", "bwsquare-motion-source")
MOTION_TICKS = ((6000, 21000, 6000), (85434, 114782))
MOTION_HASHES = {
    "neutral-motion-lit.nwgraph": "2f8eb2bc50e38ee9970caa4d89c4d035e66b19f582334209981884e73fb3dce8",
    "bwsquare-motion-source.nwgraph": "b39234c0345b56870ff5abdea8cd039879708ab8aa992f3a8a712f80c43238a7",
    "motion-lit-spec.json": "2f4a3ef56543da7ad9221541cd8b97938f6914587e50f57de2849e50d1dae648",
}
CAPTURE_BYTES = 4 * FRAME_BYTES + 6 * 96 * 96 * 16 + 3 * 256 * 192 * 16
TOTAL_CAPTURE_BYTES = CAPTURE_BYTES + 3 * 96 * 96 * 16
TWO_LIGHT_SOURCES = ("neutral-two-point", "neutral-two-point-edited")
TWO_LIGHT_HASHES = {
    "neutral-two-point.nwgraph": "b00288bd45e50fea9b0a907b64370aa856572631d3eeab7732d3f1c8b6f0c0e4",
    "neutral-two-point-edited.nwgraph": "46323b8d3a1166aea7c05da5e99fc8fd3b986e3012b38b7e5f4ef6c0443f326e",
    "bwsquare-two-point-source.nwgraph": "7758b5b2d2387c8146c4cff3473fe85f6713473f16f6e43ac54222611a1f7f44",
    "two-light-spec.json": "c6795182b4c1695b8fe38a392ab995af5cb271a180b0217aa50bd6c0ce66fd6b",
}
PROOF_INPUTS = frozenset({
    "fixtures/graphs/channels15/neutral-colors.nwgraph",
    "fixtures/graphs/channels15/neutral-colors-edited.nwgraph",
    "fixtures/graphs/channels15/bwsquare-producer-source.nwgraph",
    "fixtures/graphs/channels15/legacy-route-control.nwgraph",
    "fixtures/graphs/channels15/source-spec.json",
    "fixtures/graphs/channels15/neutral-static-lit.nwgraph",
    "fixtures/graphs/channels15/neutral-static-lit-edited.nwgraph",
    "fixtures/graphs/channels15/bwsquare-static-source.nwgraph",
    "fixtures/graphs/channels15/static-lit-spec.json",
    "fixtures/graphs/channels15/neutral-motion-lit.nwgraph",
    "fixtures/graphs/channels15/bwsquare-motion-source.nwgraph",
    "fixtures/graphs/channels15/motion-lit-spec.json",
    "fixtures/graphs/channels15/neutral-two-point.nwgraph",
    "fixtures/graphs/channels15/neutral-two-point-edited.nwgraph",
    "fixtures/graphs/channels15/bwsquare-two-point-source.nwgraph",
    "fixtures/graphs/channels15/two-light-spec.json",
})


def need(condition, message):
    if not condition:
        raise ValueError("channels15 witness: " + message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def selected(plan):
    return plan["groups"]["core"] is True and (
        bool(plan["release_samples"].get("theta")) or bool(PROOF_INPUTS.intersection(plan["paths"])))


def remaining(deadline, limit=COMMAND_SECONDS, *, selected=None):
    now = time.monotonic()
    work_left = deadline - now
    seconds = min(limit, work_left)
    typed = command_limit(limit, deadline, now)
    if selected is not None:
        selected.append((limit, work_left, typed))
    if typed is not None:
        require_command_time(typed)
    need(seconds > 0, "shared work deadline exhausted; cleanup reserve retained")
    return seconds


def observation_kwargs(observer):
    return {} if observer is None else {"observer": observer}


def observed_command(args, *, cwd, log, deadline, observer=None, role, phase="package-compile"):
    """Observe the two existing budget checks without introducing a new cap."""
    with progress.span(observer, phase, role=role, deadline=deadline):
        if observer is None:
            return host.command(args, cwd=cwd, log=log, timeout=remaining(deadline))
        selected = []
        try:
            timeout = remaining(deadline, selected=selected)
        except ValueError as exc:
            if selected and selected[0][1] <= 0 and deadline == observer.work_deadline:
                observer.note_command_limit(exc, "global-work-exhausted-before-start", cap_owner="global-work")
            raise
        try:
            return host.command(args, cwd=cwd, log=log, timeout=timeout, observer=observer)
        except subprocess.TimeoutExpired as exc:
            # When the caller's cap and the host's cap both come from the
            # same absolute work deadline, even a numeric tie has that source.
            # This identifies the selected cap, never the cause of expiry.
            # The actual inner host admission owns typed phase provenance.
            # Do not overwrite that selection with the earlier numeric cap.
            if (selected[0][2] is None and selected[0][1] <= selected[0][0] and
                    deadline == host._command_deadline == observer.work_deadline):
                observer.note_command_limit(exc, "subprocess-timeout", cap_owner="global-work")
            raise


def observed_capture(reader, package, ticks, folder, receipt, deadline, *, role, observer=None, **kwargs):
    with progress.span(observer, "capture-role", role=role, deadline=deadline):
        return host.capture_session(reader, package, ticks, folder, receipt, deadline, **kwargs,
                                    **({} if observer is None else {"observer": observer, "progress_role": role}))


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


def check_reload(before, hot, cold, *, frame_bytes=FRAME_BYTES):
    need(len(before) == len(hot) == len(cold) == frame_bytes, "reload comparison has an incomplete frame")
    need(before != cold, "color edit produced the original presented image")
    need(hot == cold, "in-place edited reload differs from cold edited load")
    return {"bytes_compared": frame_bytes, "original_sha256": sha(before),
            "reloaded_sha256": sha(hot), "cold_sha256": sha(cold)}


def check_source_package(document, model, report, *, static=False, extent=(WIDTH, HEIGHT)):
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
    owner = retained if static else raster
    rebuilt = owner.build_package(document, compiled, extent,
                                  semantic_digest=source["semantic_digest"], allow_test_payloads=False)
    need(model.flags == 1 and nwp.encode_package(rebuilt) == nwp.encode_package(model),
         "ordinary source reconstruction differs from its compiled package")
    need(report["package"]["release"] is True and
         report["package"]["sha256"] == sha(nwp.encode_package(model)), "ordinary package hash differs")
    return owner.lower_program(document, extent)


def check_edit(original, edited, before_program, after_program, *, entry="RasterWorkCS"):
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
    need(len(source_changes) == 1 and source_changes[0][1] == entry and byte_changes == source_changes,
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


def build_probe(original, program, spec, out, dxc, deadline, *, observer=None):
    text = probe_source(spec)
    source, binary = out / "bwsquare-level0-probe.hlsl", out / "bwsquare-level0-probe.dxil"
    source.write_bytes(text.encode("utf-8"))
    # Same pinned compiler and ordinary flags; invoke through the existing
    # bounded command runner so compilation consumes the shared deadline.
    observed_command([dxc, "-T", "cs_6_0", "-E", "RasterOutputCS", "-HV", "2021", "-O2",
                      "-Qstrip_reflect", "-Qstrip_debug", "-Fo", binary.name, source.name],
                     cwd=out, log=out / "probe-compile.log", deadline=deadline,
                     observer=observer, role="level0", phase="dxc-probe-compile")
    with progress.span(observer, "package-verify", role="level0", deadline=deadline):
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


def observe(reader, original, edited, probe, dispatches, out, receipt, deadline, spec, *, observer=None):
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
        observed_capture(reader, package, (TICK, TICK) if reload else (TICK,), folder, receipt, deadline,
                         role=name, observer=observer,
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
    need(receipt["frames_submitted"] == receipt["frames_captured"] == 4 and len(receipt["sessions"]) == 3,
         "incomplete four-capture, three-session witness")


def static_codes(raw, extent):
    width, height = extent
    need(len(raw) == width * height * 16, "incomplete static RGBA32F frame")
    pixels = []
    for rgba in struct.iter_unpack("<4f", raw):
        need(all(math.isfinite(value) and 0 <= value <= 1 for value in rgba) and rgba[3] == 1,
             "nonfinite, out-of-range or nonopaque static output")
        code = tuple(round(value * 255) for value in rgba)
        need(all(abs(value - channel / 255) <= 2e-6 for value, channel in zip(rgba, code)),
             "static output is not the expected UNORM8 representation")
        pixels.append(code)
    return pixels


def check_static_neutral(raw, spec, *, edited=False):
    pixels = static_codes(raw, STATIC_NEUTRAL_EXTENT)
    width = STATIC_NEUTRAL_EXTENT[0]
    observed = []
    for index, row in enumerate(spec["neutral_rois"]):
        expected = tuple(spec["neutral_edited_first_rgba8"] if edited and index == 0 else row["rgba8"])
        x0, y0, x1, y1 = row["bounds"]
        actual = {pixels[x + width * y] for y in range(y0, y1) for x in range(x0, x1)}
        need(actual == {expected}, f"static {'edited' if edited else 'original'} color region {index} differs: {sorted(actual)}")
        observed.append(list(expected))
    x, y = spec["neutral_base"]["pixel"]
    base = pixels[x + width * y]
    need(base == tuple(spec["neutral_base"]["rgba8"]), "static uncovered base color differs")
    panel = []
    if not edited:
        for row in spec["anisotropic_panel"]:
            x, y = row["pixel"]
            actual = pixels[x + width * y]
            need(all(abs(a - b) <= row["tolerance_codes"] for a, b in zip(actual, row["rgba8"])),
                 f"static anisotropic control {x},{y} differs: {actual}")
            panel.append({"pixel": [x, y], "rgba8": list(actual)})
    return {"interior_rgba8": observed, "base_rgba8": list(base), "anisotropic_panel": panel}


def check_static_source(raw, spec):
    pixels = static_codes(raw, STATIC_SOURCE_EXTENT)
    need(all(r == g == b for r, g, b, _ in pixels), "static source is not grayscale")
    need(len(spec["source_pixels"]) == 18, "expected the eighteen frozen source controls")
    observed = []
    for row in spec["source_pixels"]:
        x, y = row["pixel"]
        actual = pixels[x + STATIC_SOURCE_EXTENT[0] * y]
        need(all(abs(a - b) <= row["tolerance_codes"] for a, b in zip(actual, row["rgba8"])),
             f"static source control {x},{y} differs: {actual}")
        observed.append({"pixel": [x, y], "rgba8": list(actual)})
    return observed


def observe_static(reader, original, edited, source, dispatches, out, receipt, deadline, spec, *, observer=None):
    need(receipt["frames_submitted"] == receipt["frames_captured"] == 4 and len(receipt["sessions"]) == 3,
         "static captures require the complete Stage A prefix")
    def semantic_frame(tick, path):
        need(tick == TICK, "unexpected static capture tick")
        remaining(deadline)
        measured = (check_static_source(path.read_bytes(), spec) if path.parent.name == "static-bwsquare" else
                    check_static_neutral(path.read_bytes(), spec, edited=path.name != "before-edit.rgba32f"))
        receipt.setdefault("semantic_controls", {})[path.relative_to(out).as_posix()] = measured
    def capture(package, name, extent, reload=None):
        remaining(deadline)
        folder = out / name
        observed_capture(reader, package, (TICK, TICK) if reload else (TICK,), folder, receipt, deadline,
                         role=name, observer=observer,
                             extent=extent, frame_budget=FRAME_BUDGET, reload_after_first=reload,
                             validation=True, observe_native_failure=True, on_frame=semantic_frame)
        remaining(deadline)
        return folder / "tick_0.rgba32f"
    receipt["phase"] = "static ordinary source and in-place color edit"
    hot = capture(original, "static-source", STATIC_NEUTRAL_EXTENT, (edited, dispatches))
    before = hot.with_name("before-edit.rgba32f")
    receipt["phase"] = "static cold edited comparison"
    cold = capture(edited, "static-cold-edit", STATIC_NEUTRAL_EXTENT)
    receipt["static_edited_comparison"] = check_reload(before.read_bytes(), hot.read_bytes(), cold.read_bytes(),
                                                      frame_bytes=96 * 96 * 16)
    receipt["phase"] = "static BWSquare source assembly"
    capture(source, "static-bwsquare", STATIC_SOURCE_EXTENT)
    need(receipt["frames_submitted"] == receipt["frames_captured"] == 8 and len(receipt["sessions"]) == 6,
         "incomplete eight-capture, six-session witness")


def phase_window(args, name, deadline, observer):
    return window(getattr(args, "_phase_budget", None), name, deadline, observer, host, progress)


def run_static(args, reader, receipt, deadline, *, observer=None):
    with phase_window(args, "measurement-prepare", deadline, observer) as phase_deadline:
        with progress.span(observer, "source-authority", role="neutral-static-lit", deadline=phase_deadline):
            spec_path = FIXTURES / "static-lit-spec.json"
            spec = json.loads(spec_path.read_bytes())
            need(tuple(spec["neutral_extent"]) == STATIC_NEUTRAL_EXTENT and
                 tuple(spec["source_extent"]) == STATIC_SOURCE_EXTENT, "static control extents differ")
            shutil.copyfile(spec_path, args.out / spec_path.name)
            receipt["static_spec_sha256"] = host.digest(spec_path)
        receipt["phase"] = "static ordinary compile and source reconstruction"
        compiled = []
        for name in STATIC_SOURCES:
            with progress.span(observer, "package-build", role=name, deadline=phase_deadline):
                remaining(phase_deadline)
                source = args.out / (name + ".nwgraph")
                tracked = FIXTURES / source.name
                expected = spec["provenance"]["fixtures"][tracked.relative_to(ROOT).as_posix()]
                need(host.digest(tracked) == expected, "static fixture differs from frozen R1 bytes")
                shutil.copyfile(tracked, source)
                need(host.digest(source) == expected, "static source copy changed")
                document = compiler.load_graph(source)
                extent = STATIC_SOURCE_EXTENT if name == "bwsquare-static-source" else STATIC_NEUTRAL_EXTENT
                package, report = source.with_suffix(".nwp"), args.out / (name + "-compile.json")
                observed_command([sys.executable, ROOT / "tools/nodewerkc.py", "compile-package", source, package,
                                  "--dxc", args.dxc, "--report", report], cwd=ROOT, log=args.out / (name + "-compile.log"),
                                 deadline=phase_deadline, role=name, observer=observer)
                with progress.span(observer, "package-verify", role=name, deadline=phase_deadline):
                    model = nwp.decode_package(package.read_bytes(), allow_dev=False)
                    build = json.loads(report.read_bytes())
                    program = check_source_package(document, model, build, static=True, extent=extent)
                    receipt["ordinary_sources"].append({"source": source.name, "source_sha256": host.digest(source),
                                                        "package": package.name, "package_sha256": host.digest(package),
                                                        "report_sha256": host.digest(report),
                                                        "canonical_semantic_digest": build["source_graph"]["canonical_semantic_digest"]})
                    compiled.append((package, model, program))
    with phase_window(args, "measurement-verify", deadline, observer) as phase_deadline:
        (original, initial_model, initial_program), (edited, edited_model, edited_program), (source, _, _) = compiled
        dispatches = check_edit(initial_model, edited_model, initial_program, edited_program, entry="RetainedImageWorkCS")
        receipt["static_expected_reload_dispatches"] = dispatches
    with phase_window(args, "measurement-capture", deadline, observer) as phase_deadline:
        observe_static(reader, original, edited, source, dispatches, args.out, receipt, phase_deadline, spec,
                       **observation_kwargs(observer))
        need(host.digest(spec_path) == receipt["static_spec_sha256"], "static specification changed")


def check_motion(raw, spec, source, tick):
    controls = [row for row in spec["pixel_controls"] if (row["source"], row["tick"]) == (source, tick)]
    need(len(controls) == 1, "missing or duplicate frozen motion control group")
    controls = controls[0]
    extent = STATIC_NEUTRAL_EXTENT if source == "neutral" else STATIC_SOURCE_EXTENT
    need(tuple(controls["extent"]) == extent and controls["tolerance_codes"] == 2,
         "motion control extent or two-code tolerance differs")
    pixels = static_codes(raw, extent)
    observed = []
    for row in controls["pixels"]:
        x, y = row["pixel"]
        actual = pixels[x + extent[0] * y]
        need(all(abs(a-b) <= 2 for a, b in zip(actual, row["rgba8"])),
             f"motion {source} tick {tick} control {x},{y} differs: {actual}")
        observed.append({"pixel": [x, y], "rgba8": list(actual)})
    x, y = controls["base_pixel"]["pixel"]
    need(pixels[x + extent[0] * y] == tuple(controls["base_pixel"]["rgba8"]), "motion uncovered base differs")
    return observed


def observe_motion(reader, neutral, source, out, receipt, deadline, spec, *, observer=None):
    need(receipt["frames_submitted"] == receipt["frames_captured"] == 8 and len(receipt["sessions"]) == 6,
         "motion captures require the complete eight-frame prefix")
    for label, package, ticks, extent in zip(("neutral", "source"), (neutral, source), MOTION_TICKS,
                                            (STATIC_NEUTRAL_EXTENT, STATIC_SOURCE_EXTENT), strict=True):
        receipt["phase"] = "motion " + label + " time and seek"
        folder = out / ("motion-" + label)
        seen = []
        first_path = folder / "first-6000.rgba32f"
        def semantic_frame(tick, path):
            remaining(deadline)
            index = len(seen)
            need(index < len(ticks) and tick == ticks[index], "unexpected motion capture order")
            raw = path.read_bytes()
            key = path
            if label == "neutral" and index == 0:
                # The reader writes tick_6000 again on the final seek. Preserve
                # the first actual bytes before returning control to render B.
                first_path.write_bytes(raw)
                key = first_path
                receipt["motion_first_a"] = {"file": first_path.relative_to(out).as_posix(), "sha256": sha(raw)}
            measured = check_motion(raw, spec, label, tick)
            receipt.setdefault("semantic_controls", {})[key.relative_to(out).as_posix()] = measured
            if label == "neutral" and index > 0:
                original = first_path.read_bytes()
                need(sha(original) == receipt["motion_first_a"]["sha256"], "preserved first A changed")
                if index == 1:
                    need(raw != original, "motion B is identical to A")
                else:
                    need(raw == original, "motion seek A differs from the preserved first A")
                    receipt["motion_seek_comparison"] = {"bytes_compared": len(raw),
                        "first_sha256": sha(original), "seek_sha256": sha(raw), "middle_sha256": seen[1]}
            seen.append(sha(raw))
        remaining(deadline)
        body = observed_capture(reader, package, ticks, folder, receipt, deadline,
                                role="motion-" + label, observer=observer,
                                    extent=extent, frame_budget=FRAME_BUDGET, reload_after_first=None,
                                    validation=True, observe_native_failure=True, on_frame=semantic_frame)
        remaining(deadline)
        need(len(seen) == len(ticks) and "reload" not in body and
             not any(row.get("event") == "reload" for row in body["events"]),
             "motion session was incomplete or reloaded a package")
    need(receipt["frames_submitted"] == receipt["frames_captured"] == FRAME_BUDGET and len(receipt["sessions"]) == 8,
         "incomplete thirteen-capture, eight-session witness")
    receipt["motion_seek_evidence"] = spec["neutral_seek_equality"]


def run_motion(args, reader, receipt, deadline, *, observer=None):
    with phase_window(args, "measurement-prepare", deadline, observer) as phase_deadline:
        with progress.span(observer, "source-authority", role="neutral-motion-lit", deadline=phase_deadline):
            spec_path = FIXTURES / "motion-lit-spec.json"
            need(host.digest(spec_path) == MOTION_HASHES[spec_path.name], "motion specification differs from approved R2")
            spec = json.loads(spec_path.read_bytes())
            shutil.copyfile(spec_path, args.out / spec_path.name)
            receipt["motion_spec_sha256"] = host.digest(spec_path)
        receipt["phase"] = "motion ordinary compile and source reconstruction"
        packages = []
        for name, extent in zip(MOTION_SOURCES, (STATIC_NEUTRAL_EXTENT, STATIC_SOURCE_EXTENT), strict=True):
            with progress.span(observer, "package-build", role=name, deadline=phase_deadline):
                remaining(phase_deadline)
                source = args.out / (name + ".nwgraph")
                tracked = FIXTURES / source.name
                need(host.digest(tracked) == MOTION_HASHES[source.name], "motion fixture differs from frozen R2 bytes")
                shutil.copyfile(tracked, source)
                need(host.digest(source) == MOTION_HASHES[source.name], "motion source copy changed")
                document = compiler.load_graph(source)
                need(retained.read(document).version == 5, "motion source has the wrong consumer version")
                package, report = source.with_suffix(".nwp"), args.out / (name + "-compile.json")
                observed_command([sys.executable, ROOT / "tools/nodewerkc.py", "compile-package", source, package,
                                  "--dxc", args.dxc, "--report", report], cwd=ROOT, log=args.out / (name + "-compile.log"),
                                 deadline=phase_deadline, role=name, observer=observer)
                with progress.span(observer, "package-verify", role=name, deadline=phase_deadline):
                    model = nwp.decode_package(package.read_bytes(), allow_dev=False)
                    build = json.loads(report.read_bytes())
                    program = check_source_package(document, model, build, static=True, extent=extent)
                    need(len(model.resources) == 40 and len(model.root_signatures) == 10,
                         "motion changed the fixed static allocation")
                    receipt["ordinary_sources"].append({"source": source.name, "source_sha256": host.digest(source),
                                                        "package": package.name, "package_sha256": host.digest(package),
                                                        "report_sha256": host.digest(report),
                                                        "canonical_semantic_digest": build["source_graph"]["canonical_semantic_digest"],
                                                        "retained_version": 5, "resources": 40, "roots": 10,
                                                        "initialization_instructions": len(program.initialization),
                                                        "frame_instructions": len(program.frame_body)})
                    packages.append(package)
    with phase_window(args, "measurement-capture", deadline, observer) as phase_deadline:
        observe_motion(reader, *packages, args.out, receipt, phase_deadline, spec, **observation_kwargs(observer))
        need(host.digest(spec_path) == receipt["motion_spec_sha256"], "motion specification changed")


def check_two_light(raw, spec, source):
    groups = [row for row in spec["pixel_controls"] if (row["source"], row["tick"]) == (source, 6000)]
    need(len(groups) == 1, "missing or duplicate two-light control group")
    controls = groups[0]
    need(tuple(controls["extent"]) == STATIC_NEUTRAL_EXTENT and controls["tolerance_codes"] == 2 and
         len(controls["pixels"]) == 12, "two-light extent/count/tolerance differs")
    pixels = static_codes(raw, STATIC_NEUTRAL_EXTENT)
    observed = []
    for row in controls["pixels"]:
        x, y = row["pixel"]
        actual = pixels[x + 96 * y]
        need(all(abs(a-b) <= 2 for a, b in zip(actual, row["rgba8"])),
             f"two-light {source} control {x},{y} differs: {actual}")
        observed.append({"pixel": [x, y], "rgba8": list(actual)})
    x, y = controls["base_pixel"]["pixel"]
    need(pixels[x + 96 * y] == tuple(controls["base_pixel"]["rgba8"]), "two-light uncovered base differs")
    return observed


def check_two_light_edit(original, edited, before_program, after_program):
    for field in ("resources", "parameters", "root_signatures", "initialization", "frame"):
        need(getattr(original, field) == getattr(edited, field), "shadow edit changed the fixed program")
    need(len(original.shaders) == len(edited.shaders) == len(before_program.shaders) == len(after_program.shaders) == 58,
         "two-light neutral shader count differs")
    source_changes, byte_changes = [], []
    for a, b, sa, sb in zip(original.shaders, edited.shaders, before_program.shaders, after_program.shaders, strict=True):
        need(replace(b, blob=a.blob) == a, "shadow edit changed shader binding metadata")
        if sa.generated.hlsl != sb.generated.hlsl:
            source_changes.append((a.shader_id, a.entry_point))
        if a.blob != b.blob:
            byte_changes.append((a.shader_id, a.entry_point))
    need(source_changes == byte_changes == [(2027, "RetainedLightPS"), (2029, "RetainedLightPS")],
         "shadow edit must change exactly both light pixel roles")
    dispatches = sum(row.opcode == "init.dispatch" for row in edited.initialization)
    need(dispatches == 25, "two-light neutral must retain all 25 INIT dispatches")
    return dispatches


def observe_two_light(reader, original, edited, dispatches, out, receipt, deadline, spec, *, observer=None):
    need(receipt["frames_submitted"] == receipt["frames_captured"] == FRAME_BUDGET and len(receipt["sessions"]) == 8,
         "two-light captures require the complete thirteen-frame prefix")
    need(dispatches == 25, "two-light reload requires the full 25-dispatch INIT bank")
    def semantic_frame(tick, path):
        need(tick == 6000, "unexpected two-light capture tick")
        remaining(deadline)
        source = TWO_LIGHT_SOURCES[0 if path.name == "before-edit.rgba32f" else 1]
        measured = check_two_light(path.read_bytes(), spec, source)
        receipt.setdefault("semantic_controls", {})[path.relative_to(out).as_posix()] = measured
    def capture(package, name, reload=None):
        remaining(deadline)
        folder = out / name
        observed_capture(reader, package, (6000, 6000) if reload else (6000,), folder, receipt, deadline,
                         role=name, observer=observer,
                             extent=STATIC_NEUTRAL_EXTENT, frame_budget=TOTAL_FRAME_BUDGET,
                             reload_after_first=reload, validation=True, observe_native_failure=True,
                             on_frame=semantic_frame)
        remaining(deadline)
        return folder / "tick_6000.rgba32f"
    receipt["phase"] = "two-light source and full-bank shadow-policy reload"
    hot = capture(original, "two-light-source", (edited, dispatches))
    receipt["phase"] = "two-light cold edited comparison"
    cold = capture(edited, "two-light-cold-edit")
    receipt["two_light_edited_comparison"] = check_reload(hot.with_name("before-edit.rgba32f").read_bytes(),
        hot.read_bytes(), cold.read_bytes(), frame_bytes=96 * 96 * 16)
    need(receipt["frames_submitted"] == receipt["frames_captured"] == TOTAL_FRAME_BUDGET and
         len(receipt["sessions"]) == 10, "incomplete sixteen-capture, ten-session witness")


def run_two_light(args, reader, receipt, deadline, *, observer=None):
    with phase_window(args, "measurement-prepare", deadline, observer) as phase_deadline:
        with progress.span(observer, "source-authority", role="neutral-two-point", deadline=phase_deadline):
            receipt["phase"] = "two-light frozen source authentication"
            for name, expected in TWO_LIGHT_HASHES.items():
                remaining(phase_deadline)
                tracked, copied = FIXTURES / name, args.out / name
                need(host.digest(tracked) == expected, "two-light fixture differs from approved R2")
                shutil.copyfile(tracked, copied)
                need(host.digest(copied) == expected, "two-light source copy changed")
            spec = json.loads((args.out / "two-light-spec.json").read_bytes())
            need(spec["native_total_frames"] == TOTAL_FRAME_BUDGET and spec["native_total_sessions"] == 10 and
                 len(spec["native_captures"]) == 3, "two-light capture selection differs from R2")
            receipt["two_light_inputs"] = TWO_LIGHT_HASHES
            receipt["two_light_source_native"] = "deferred-to-source-adoption; no third observer package"
        receipt["phase"] = "two-light ordinary compile and source reconstruction"
        compiled = []
        for name in TWO_LIGHT_SOURCES:
            with progress.span(observer, "package-build", role=name, deadline=phase_deadline):
                remaining(phase_deadline)
                source = args.out / (name + ".nwgraph")
                document = compiler.load_graph(source)
                need(document.nodes["render"].version == "6.0.0" and retained.read(document).version == 5,
                     "two-light source6 must map explicitly to wire5")
                package, report = source.with_suffix(".nwp"), args.out / (name + "-compile.json")
                observed_command([sys.executable, ROOT / "tools/nodewerkc.py", "compile-package", source, package,
                                  "--dxc", args.dxc, "--report", report], cwd=ROOT, log=args.out / (name + "-compile.log"),
                                 deadline=phase_deadline, role=name, observer=observer)
                with progress.span(observer, "package-verify", role=name, deadline=phase_deadline):
                    model = nwp.decode_package(package.read_bytes(), allow_dev=False)
                    build = json.loads(report.read_bytes())
                    program = check_source_package(document, model, build, static=True, extent=STATIC_NEUTRAL_EXTENT)
                    need(len(model.resources) == 40 and len(model.root_signatures) == 10,
                         "two-light source changed the existing allocation")
                    receipt["ordinary_sources"].append({"source": source.name, "source_sha256": host.digest(source),
                        "package": package.name, "package_sha256": host.digest(package), "report_sha256": host.digest(report),
                        "canonical_semantic_digest": build["source_graph"]["canonical_semantic_digest"],
                        "source_renderer_version": 6, "retained_version": 5, "resources": 40, "roots": 10,
                        "initialization_instructions": len(program.initialization), "frame_instructions": len(program.frame_body)})
                    compiled.append((package, model, program))
    with phase_window(args, "measurement-verify", deadline, observer) as phase_deadline:
        (original, first_model, first_program), (edited, edited_model, edited_program) = compiled
        dispatches = check_two_light_edit(first_model, edited_model, first_program, edited_program)
        receipt["two_light_expected_reload_dispatches"] = dispatches
    with phase_window(args, "measurement-capture", deadline, observer) as phase_deadline:
        observe_two_light(reader, original, edited, dispatches, args.out, receipt, phase_deadline, spec,
                          **observation_kwargs(observer))
        need(all(host.digest(FIXTURES / name) == expected for name, expected in TWO_LIGHT_HASHES.items()),
             "two-light frozen inputs changed during observation")


def run(args, receipt, deadline, *, observer=None):
    with phase_window(args, "measurement-prepare", deadline, observer) as phase_deadline:
        with progress.span(observer, "reader-eligibility", deadline=phase_deadline):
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
            if getattr(args, "_phase_budget", None) is not None:
                from nw55_parallel import transferred_reader
                reader, info = transferred_reader(args.reader_receipt, revision, tree, args.dxc)
                receipt["producer_adapter"] = info.get("producer_adapter")
                receipt["reader_bundle_sha256"] = os.environ["NW55_READER_DIGEST"]
            else:
                reader, info = eligible_reader(args.reader_receipt, revision, tree, args.dxc)
            receipt.update(revision=revision, tree=tree, plan_id=plan["id"], shared_raster_status=info["status"],
                           reader_sha256=host.digest(reader), dxc_sha256=host.digest(args.dxc),
                           reader_receipt_sha256=host.digest(args.reader_receipt), toolchain_sha256=info["toolchain_sha256"])
        with progress.span(observer, "source-staging", deadline=phase_deadline):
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
            with progress.span(observer, "package-build", role=name, deadline=phase_deadline):
                remaining(phase_deadline)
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
                observed_command([sys.executable, ROOT / "tools/nodewerkc.py", "compile-package", source, package,
                                  "--dxc", args.dxc, "--report", report], cwd=ROOT, log=args.out / (name + "-compile.log"),
                                 deadline=phase_deadline, role=name, observer=observer)
                with progress.span(observer, "package-verify", role=name, deadline=phase_deadline):
                    model = nwp.decode_package(package.read_bytes(), allow_dev=False)
                    build = json.loads(report.read_bytes())
                    program = check_source_package(document, model, build)
                    receipt["ordinary_sources"].append({"source": source.name, "source_sha256": host.digest(source),
                                                        "package": package.name, "package_sha256": host.digest(package),
                                                        "report_sha256": host.digest(report),
                                                        "canonical_semantic_digest": build["source_graph"]["canonical_semantic_digest"]})
                    compiled.append((package, model, program))
    with phase_window(args, "measurement-verify", deadline, observer) as phase_deadline:
        (original, initial_model, initial_program), (edited, edited_model, edited_program), (_, bw_model, bw_program) = compiled
        dispatches = check_edit(initial_model, edited_model, initial_program, edited_program)
        receipt["expected_reload_dispatches"] = dispatches
        receipt["phase"] = "bounded final-output probe compile"
        probe, receipt["diagnostic_delta"] = build_probe(bw_model, bw_program, spec, args.out, args.dxc, phase_deadline,
                                                         **observation_kwargs(observer))
    with phase_window(args, "measurement-capture", deadline, observer) as phase_deadline:
        observe(reader, original, edited, probe, dispatches, args.out, receipt, phase_deadline, spec,
                **observation_kwargs(observer))
    run_static(args, reader, receipt, deadline, **observation_kwargs(observer))
    run_motion(args, reader, receipt, deadline, **observation_kwargs(observer))
    run_two_light(args, reader, receipt, deadline, **observation_kwargs(observer))
    with phase_window(args, "measurement-verify", deadline, observer) as phase_deadline:
        need(host.digest(args.dxc) == receipt["dxc_sha256"] and host.digest(spec_path) == receipt["source_spec_sha256"],
             "compiler or independent source specification changed")
        receipt["capture_bytes"] = TOTAL_CAPTURE_BYTES
        receipt["adapter_meaning"] = ("Windows D3D12 software raster semantics; no physical/performance claim"
                                      if receipt["adapter"]["adapter_is_software"] else
                                      "Observed Windows D3D12 adapter; no performance claim")
    if getattr(args, "_phase_budget", None) is not None:
        from nw55_parallel import same_adapter_class
        need(same_adapter_class(receipt.get("producer_adapter"), receipt["adapter"]),
             "consumer adapter class differs from reader producer")
    receipt["phase"] = "complete"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reader-receipt", type=Path, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--dxc", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--native-phase-progress", action="store_true",
                        help="opt in to parent-only NW-55 console and sidecar observations")
    parser.add_argument("--phase-budgets", action="store_true",
                        help="selected parallel integration or diagnostic lane")
    args = parser.parse_args(argv)
    mode = lane_mode("channels15", args) if args.phase_budgets else None
    args.out = args.out.resolve()
    args.dxc = args.dxc.resolve()
    args.reader_receipt = args.reader_receipt.resolve()
    args.out.mkdir(parents=True, exist_ok=False)
    observer = None
    if args.native_phase_progress:
        sink = None
        try:
            sink = progress.ConsoleSidecar(sys.stderr, args.out / "native-phase-progress.jsonl")
            observer = progress.Observer(sink)
        except (OSError, RuntimeError):
            if sink is not None:
                try:
                    sink.close()
                except OSError:
                    pass
    started = time.monotonic()
    args._phase_budget = (CumulativePhaseBudget(started, COMMAND_SECONDS, clock=time.monotonic,
                                               allocations=CHANNELS15_PHASE_SECONDS)
                          if mode is not None else None)
    deadline = (args._phase_budget.deadline if args._phase_budget is not None
                else started + COMMAND_SECONDS - CLEANUP_SECONDS)
    total_seconds = (3 * COMMAND_SECONDS + CLEANUP_SECONDS if mode is not None else COMMAND_SECONDS)
    old_deadline, host._command_deadline = host._command_deadline, deadline
    receipt = {"format": "nodewerk.multipart-raster-witness.v1", "scope": "channels15-v2-static-v3-affine-v5-and-independent-light-source6",
               "extent": [WIDTH, HEIGHT], "tick": TICK, "frame_budget": TOTAL_FRAME_BUDGET,
               "static_extents": [list(STATIC_NEUTRAL_EXTENT), list(STATIC_SOURCE_EXTENT)],
               "phase": "reader eligibility", "sessions": [], "frames_submitted": 0, "frames_captured": 0,
               "run_id": os.environ.get("GITHUB_RUN_ID"), "run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT"),
               "requested_revision": args.revision, "status": "stopped",
               "budget_seconds": {"total": COMMAND_SECONDS, "cleanup_reserve": CLEANUP_SECONDS}}
    if mode is not None:
        receipt.update(format="nodewerk.multipart-raster-witness.phase-budgets.v3",
                       lane_mode=mode, integration_qualification=False,
                       budget_seconds={"total": total_seconds, "cleanup_reserve": CLEANUP_SECONDS,
                                       "phase_seconds": dict(CHANNELS15_PHASE_SECONDS), "work": 3 * COMMAND_SECONDS})
    try:
        if observer is not None:
            observer.begin_work(started, deadline)
        with progress.span(observer, "work"):
            run(args, receipt, deadline, **observation_kwargs(observer))
            if args._phase_budget is not None:
                receipt["phase"] = "final work completion"
                receipt.update(args._phase_budget.complete())
                receipt["phase"] = "complete"
            else:
                remaining(deadline)
            receipt["status"] = "passed"
    except Exception as exc:
        receipt["reason"] = str(exc)
        receipt["first_failure"] = {"phase": receipt["phase"], "reason": str(exc),
                                    "frames_submitted": receipt["frames_submitted"],
                                    "frames_captured": receipt["frames_captured"]}
    finally:
        host._command_deadline = old_deadline
        if args._phase_budget is not None:
            receipt["phase_elapsed_seconds"] = dict(args._phase_budget.spent)
            publish_candidate_receipt(args._phase_budget, receipt, CLEANUP_SECONDS,
                                      lambda: host.save(args.out / "receipt.json", receipt))
        else:
            receipt["elapsed_seconds"] = round(time.monotonic() - started, 6)
            if receipt["elapsed_seconds"] > total_seconds:
                receipt["status"] = "stopped"
                receipt.setdefault("reason", "shared command deadline exceeded including cleanup")
            host.save(args.out / "receipt.json", receipt)
    print(json.dumps({key: receipt.get(key) for key in ("status", "phase", "reason", "frames_submitted", "frames_captured")}))
    if observer is not None:
        observer.finish()
    return int(receipt["status"] != "passed")


if __name__ == "__main__":
    raise SystemExit(main())
