"""Portable source witness for start004's projected glyph. No renderer is run."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import sys


Q = 1 << 16
U = Q * Q                          # denominator for ideal, signed, pre-wrap UV
SAMPLES_PER_BEAT = 20045
FR_BLOB = "7a46df95f4affc861172dc6a0d224ad66ea4645b"
# Independent source pins, not digests computed from a sibling in this kit.
# The old SDF child remains the immutable Spline 11 oracle in the repository
# portable/native owners; this source-kit witness now inspects the live raster.
BUNT_SOURCE_SHA256 = "e34fd960603753e070ab716ea3385ce8857b45365f564dcc513aac4853f44e68"
HISTORICAL_START004_SOURCE_SHA256 = "48864d448e0d44cf677b56dce2016ace6df8e614b4d45198616d20e39eda60e4"
START004_SOURCE_SHA256 = "168adfbb4a36140a6b7a5280df357a7a38ed7e74a41a1398f0b50d644b8f7617"
SOURCE_CUTS = ((0x080000, 0x180000), (0x553000, 0x560000), (0x577000, 0x580000))
LOCAL_STARTS = (0, 349083, 366810)
RESET_Q16 = 0x7fee
END_X_Q16 = 0xfffe78ff - (1 << 32)
# Independent source/clock landmarks (entry, last displayed, right excluded).
EDGES = ((0, 65535, 65536), (1, 65531, 65536), (1, 65528, 65536))


def check(ok, message):
    if not ok:
        raise ValueError(message)


def ceil_div(n, d):
    return -(-n // d)


def first_master(beat_q16):
    # First 44.1 kHz sample satisfying the ORIGINAL beat threshold, then
    # first 48 kHz master tick that can select it. Two different clock domains.
    return ceil_div(160 * ceil_div(beat_q16 * SAMPLES_PER_BEAT, Q), 147)


def phase_at_sample(sample, start, end):
    # Diagnostic controls can be negative outside the cut: floor deliberately,
    # never clamp or pretend negative extrapolation is an executed FR spline.
    return ((sample * Q // SAMPLES_PER_BEAT - start) * Q) // (end - start)


@dataclass(frozen=True)
class Cut:
    beat_start: int
    beat_end: int
    master_start: int
    master_end: int
    local_start: int

    def phase(self, child_tick):
        check(type(child_tick) is int and
              self.local_start <= child_tick < self.local_start + self.master_end - self.master_start,
              "child tick outside half-open occurrence")
        master = self.master_start + (child_tick - self.local_start)
        sample = master * 147 // 160       # do not floor the two addends separately
        phase = phase_at_sample(sample, self.beat_start, self.beat_end)
        check(0 <= phase < Q, "active tick outside original cue")
        return sample, phase


def ideal_pre_wrap(phase_q16, projected_u=-U // 8):
    """Integer numerator over 2**32; projection is already scaled/rotated.

    Zero-TCB, two-key Hermite reduces to a straight line in exact arithmetic.
    Do not identify it with rounded GenSpline/sFtol output or a shader value.
    """
    check(type(phase_q16) is int and 0 <= phase_q16 <= Q, "invalid source phase")
    return projected_u + RESET_Q16 * Q + END_X_Q16 * phase_q16


def authenticate_project(path):
    raw = path.read_bytes()
    check(hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest() == FR_BLOB,
          "FR project is not the pinned original Git blob")
    text = raw.decode("latin1")
    rows = []
    for lo, hi, body in re.findall(
            r"t0=0x([0-9a-f]{4}\.[0-9a-f]{4});t1=0x([0-9a-f]{4}\.[0-9a-f]{4});"
            r"if\(\(SystemBeat>=t0\) & \(SystemBeat<t1\)\)\s*\{([^{}]*)\}", text):
        if "load start004; RenderChain();" in body:
            check("time = (SystemBeat-t0)/(t1-t0);" in body and
                  "load Spline_12; start004_anim030.translate = start004_anim030.translate + SplineCalc3(time);" in body,
                  "missing source material clock/translation assignment")
            rows.append(tuple(int(s.replace(".", ""), 16) for s in (lo, hi)))
    check(tuple(sorted(rows)) == SOURCE_CUTS, "original rendered occurrences differ")
    check("load start004; FindLabel(7); store start004_anim030;" in text and
          "start004_anim030.translate = [0x0000.7fee,0x0000.7fee,0x0000.7fee];" in text,
          "original matrix label/reset differ")
    check(re.search(r"Spline\(3,0x0000\.0000,0x0000\.0000\);\s*"
                    r"SplineKey3\(0x0000\.0000,\[0x0000\.0000,0x0000\.0000,0x0000\.0000\]\);\s*"
                    r"SplineKey3\(0x0001\.0000,\[0xfffe\.78ff,0x0000\.0000,0x0000\.0000\]\);\s*"
                    r"store Spline_12;", text), "original Spline 12 keys differ")


def pinned_graph(path, expected, role):
    """Authenticate and parse the SAME bytes, allowing only uniform CRLF checkout conversion."""
    import nw03_compiler as compiler

    raw = path.read_bytes()
    if b"\r" in raw:
        canonical = raw.replace(b"\r\n", b"\n")
        check(b"\r" not in canonical and canonical.replace(b"\n", b"\r\n") == raw,
              role + ": mixed or bare CR line endings")
    else:
        canonical = raw
    check(hashlib.sha256(canonical).hexdigest() == expected, role + ": canonical source mismatch")
    document, diagnostics = compiler.parse_graph_text(canonical.decode("utf-8"), source_name=str(path))
    check(document is not None and not any(d.get("severity") == "error" for d in diagnostics),
          role + ": invalid graph")
    return document


def connected_source(graph):
    import nw03_compiler as compiler
    import nw06_raster as raster
    import nw06_raster_projection as projection
    import nw20_composition as composition

    doc = compiler.load_graph(graph)
    # Use the stock editable-source preflight; it validates the complete
    # connected clip lane, including cycles, disconnected clips and 48 kHz.
    end = composition.release_sample_end(doc)
    root, = (n for n in doc.nodes.values() if n.operator_id == "nw.film.compose")
    node = doc.nodes[root.inputs["clips"][0]]
    backwards = []
    while node.operator_id == "nw.film.clip":
        backwards.append(node)
        node = doc.nodes[node.inputs["previous"][0]]
    cursor = 0
    actual = []
    opening = None
    for node in reversed(backwards):
        duration, = node.params["duration"]
        next_tick = cursor + int(duration)
        if cursor == 0:
            opening = (node.params["production"], node.params["local_start"], next_tick)
        if node.params["production"] == ["start004.nwgraph"]:
            local, = node.params["local_start"]
            actual.append((cursor, next_tick, int(local)))
        cursor = next_tick
    cuts = tuple(Cut(lo, hi, first_master(lo), first_master(hi), local)
                 for (lo, hi), local in zip(SOURCE_CUTS, LOCAL_STARTS, strict=True))
    check(actual == [(c.master_start, c.master_end, c.local_start) for c in cuts],
          "connected start004 clock differs from original source cuts/child origins")
    check(end == cursor, "connected clip extent mismatch")
    check(opening == (["bunt.nwgraph"], ["0"], cuts[0].master_start), "wrong connected Bunt donor")
    # Preserve the independently pinned no-track donor beside the promoted
    # child. Its unchanged material fields remain the source baseline.
    donor = raster.read(pinned_graph(graph.with_name("bunt.nwgraph"), BUNT_SOURCE_SHA256, "Bunt donor"))
    check(len(donor.passes) == 2 and
          [(p["coordinates"], p["uv_translation"], p["blend"]) for p in donor.passes] ==
          [("camera_normal", (0., 0., 0.), "replace"),
           ("camera_position", (RESET_Q16 / Q,) * 3, "add")],
          "stock no-track two-pass donor contract differs")
    check([[layer["type"] for layer in tex["layers"]] for tex in donor.textures] ==
          [["glow_rect"] * 6, ["glyph_outline"]] and
          not any(projection.FIELD in pas for pas in donor.passes),
          "wrong ordered procedural textures or tracked donor")
    # Spline 11 is *after* projected sampling. The actual editable late layer
    # masks both endpoints, so those final pixels cannot prove a clock.
    leaf = pinned_graph(graph.with_name("start004.nwgraph"), START004_SOURCE_SHA256, "start004 live child")
    scene = raster.read(leaf)
    expected = projection.Track(projection.Clock(147, 160, SAMPLES_PER_BEAT), RESET_Q16,
        RESET_Q16 + END_X_Q16, tuple(projection.Window(c.local_start,
            c.local_start + c.master_end - c.master_start, c.master_start, c.beat_start, c.beat_end)
            for c in cuts))
    check(len(scene.passes) == 2 and projection.FIELD not in scene.passes[0] and
          scene.passes[1].get(projection.FIELD) == expected and
          scene.passes[1]["uv_translation"] == (RESET_Q16 / Q,) * 3 and
          scene.duration == 379082, "live projected material clock or reset differs")
    layers = scene.layers
    check(len(layers) == 1 and layers[0].blend == "multiply", "live late layer differs")
    for c in cuts:
        first = c.local_start
        last = first + c.master_end - c.master_start - 1
        check(layers[0].codes(first) == layers[0].codes(last) == (0, 0, 0) and
              any(layers[0].codes((first + last) // 2)), "lost stock late-layer visibility control")
    return cuts


def verify(cuts):
    report = []
    for c, edges in zip(cuts, EDGES, strict=True):
        check(c.master_start < c.master_end and 0 <= c.beat_start < c.beat_end, "empty cut")
        # Independent inequalities identify each unique floor; no second call
        # to phase_at_sample and no rounded duration scaling or GPU readback.
        count = c.master_end - c.master_start
        for offset in range(count):
            t = c.master_start + offset
            sample, p = c.phase(c.local_start + offset)
            check(sample * 160 <= 147*t < (sample+1)*160, "incorrect source sample")
            # phase p means ceil(startBeat + p*width/Q) <= integer beat
            # < ceil(startBeat + (p+1)*width/Q). Compare on the raw sample
            # integer lattice instead of generating the same beat/phase result.
            width = c.beat_end - c.beat_start
            low = c.beat_start + ceil_div(p*width, Q)
            high = c.beat_start + ceil_div((p+1)*width, Q)
            check(low * SAMPLES_PER_BEAT <= sample * Q < high * SAMPLES_PER_BEAT,
                  "incorrect normalized source phase")
        first = c.phase(c.local_start)[1]
        last = c.phase(c.local_start + count - 1)[1]
        right = phase_at_sample(c.master_end*147//160, c.beat_start, c.beat_end)
        check((first, last, right) == edges, "incorrect entry/last/excluded marker")
        for outside in (c.local_start - 1, c.local_start + count):
            try:
                c.phase(outside)
            except ValueError:
                continue
            raise ValueError("outside tick admitted")
        report.append({"master": [c.master_start, c.master_end], "child_origin": c.local_start,
                       "displayed": count, "phase_first_last_excluded": [first, last, right]})

    # Known broken implementation: separate the absolute origin from the local
    # tick and floor both. At the second return it even moves before the cut.
    for c, dt, good, wrong in ((cuts[1], 1, (1707585, 6), (1707584, 1)),
                               (cuts[2], 0, (1752685, 1), (1752684, -6))):
        child = c.local_start + dt
        split = (c.master_start - c.local_start)*147//160 + child*147//160
        check(c.phase(child) == good and (split, phase_at_sample(split, c.beat_start, c.beat_end)) == wrong,
              "lost split-floor discriminator")
    # Exact raw signed rational at a neutral, non-integral projected U. A
    # one-period bug is invisible after sampling; black layer endpoints are
    # not a clock oracle. This is a material-domain control, not an image.
    probes = [ideal_pre_wrap(p) for p in (0, Q//4, Q//2)]
    check(probes == [1609433088, -30556160, -1670545408], "incorrect signed pre-wrap translation")
    check((probes[-1] + U) != probes[-1] and (probes[-1] + U) % U == probes[-1] % U,
          "lost full-period ambiguity")
    return {"scope": "editable source and rational projection control only", "occurrences": report,
            "displayed_ticks": sum(x["displayed"] for x in report),
            "neutral_pre_wrap_x_q32": probes, "neutral_wrapped_x_q32": [p % U for p in probes]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sdk-root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--fr-project", type=Path, help="optional unmodified pinned CSL; never downloaded")
    args = parser.parse_args()
    sys.path.insert(0, str(args.sdk_root.resolve() / "tools"))
    if args.fr_project:
        authenticate_project(args.fr_project)
    result = verify(connected_source(Path(__file__).with_name("candytron.nwgraph")))
    result["original_csl_checked"] = bool(args.fr_project)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
