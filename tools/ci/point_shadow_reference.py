"""Frozen neutral source and independent point-shadow pixel controls.

No authored production is read by this mandatory witness. The omitted-policy
arm is the exact reviewed fixture; the selected arm changes only its policy.
"""
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import json
import math
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import film_point_shadow_casters as casters
import nw03_compiler as compiler
import nw13_film as film

FIXTURE = "fixtures/release-samples/point-shadow/neutral-stock.nwgraph"
FIXTURE_SHA = "d82f695f3c48763ece3fd399415bd890dae64f0ed7b16556d08f26005a3f9df2"
EXTENT = (64, 48)
TICK = 0
FRAME_BYTES = 64 * 48 * 16
TOLERANCE = .004
ANCHORS = (
    ((34, 17), (.053, .049, .045), (.33723189463566, .2931749614667163, .24911802829777252)),
    ((46, 13), (.053, .049, .045), (.053, .049, .045)),
    ((7, 7), (.38374817499811564, .525100848303717, .6664535216093184),
              (.38374817499811564, .525100848303717, .6664535216093184)),
)
NEGATIVE_RGB = {
    (1, "global-off"): (.2390214567280823, .20846970138488016, .1779179460416779),
    (2, "removed"): (1., .9785535622076171, .8377144852534917),
}


def need(condition, reason):
    if not condition:
        raise ValueError("point-shadow witness: " + reason)


def digest(raw):
    return sha256(raw).hexdigest()


def encoded(value):
    return (json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def parsed(raw):
    document, issues = compiler.parse_graph_text(raw.decode(), source_name="point-shadow.nwgraph")
    need(document is not None and not issues, "source graph is invalid")
    roots = compiler._reachable_shader_roots(document)
    need(len(roots) == 1 and roots[0].operator_id == film.OPERATOR, "one ordinary film root required")
    return document, roots[0]


def edit(document, field, action):
    root, = compiler._reachable_shader_roots(document)
    value = json.loads(root.params[field][0])
    action(value)
    root.params[field] = [json.dumps(value, sort_keys=True, separators=(",", ":"))]


def sources():
    raw = (ROOT / FIXTURE).read_bytes()
    need(digest(raw) == FIXTURE_SHA, "frozen neutral fixture changed")
    selected, _ = parsed(raw)
    edit(selected, "production", lambda p: p.update(point_shadow_casters={"version": 1, "exclude": ["excluded"]}))
    return {"stock": raw, "selected": compiler.emit_semantic_graph_text(selected).encode()}


def roles(raw):
    """Independently lower the three stateless roles before reading any blob."""
    document, root = parsed(raw)
    data, dispatch, _ = film.admit_film(document, root)
    need(dispatch.profile == "production-v1" and (dispatch.width, dispatch.height) == EXTENT
         and not data[-1] and not data[3].film_solid_surfaces and not data[3].film_surfaces,
         "neutral package has an unexpected renderer or extent")
    generated, diagnostics = compiler.lower_to_fused_hlsl(document, point_shadow_primary=False)
    need(not diagnostics and len(generated) == 1, "neutral source did not lower to one primary")
    primary = generated[0]
    result = []
    for entry in ("CSMain", "FilmPrepare", "FilmRefit"):
        shader = replace(primary, entry_point=entry)
        policy = data[3].film_point_shadow_casters
        if policy is not None:
            shader = replace(shader, hlsl=casters.specialize(shader.hlsl, policy, entry))
        result.append(shader)
    return result


def reference():
    """Freeze positive values and disjoint stale/global/removed controls first."""
    raw = sources()
    documents = {name: parsed(value)[0] for name, value in raw.items()}
    documents["global-off"] = deepcopy(documents["stock"])
    edit(documents["global-off"], "production", lambda p: p["rendering"].update(shadows=False))
    documents["removed"] = deepcopy(documents["stock"])
    edit(documents["removed"], "scene", lambda s: s.update(objects=[o for o in s["objects"] if o["id"] != "excluded"]))
    frames = {}
    for name, document in documents.items():
        root, = compiler._reachable_shader_roots(document)
        frames[name] = film.FrameOracle(document, root).sample(TICK)
    need(frames["stock"][1] == frames["selected"][1], "selection changed primary visibility/depth")
    rows = []
    for index, (pixel, stock, selected) in enumerate(ANCHORS):
        offset = 4 * (pixel[1] * EXTENT[0] + pixel[0])
        values = {name: [min(1., max(0., v)) for v in sample[0][offset:offset + 3]]
                  for name, sample in frames.items()}
        for name, frozen in (("stock", stock), ("selected", selected)):
            need(all(abs(a - b) < 1e-12 for a, b in zip(values[name], frozen, strict=True)),
                 "independent CPU values changed from the reviewed neutral anchors")
        # Host libm can differ in the last bit. Emit only reviewed constants
        # after checking the local independent oracle, never its intermediates.
        frozen = {"stock": list(stock), "selected": list(selected)}
        for (anchor, name), expected in NEGATIVE_RGB.items():
            if anchor == index:
                need(all(abs(a - b) < 1e-12 for a, b in zip(values[name], expected, strict=True)),
                     "independent negative changed from the frozen source control")
                frozen[name] = list(expected)
        rows.append(dict(pixel=list(pixel), **frozen))
    controls = ((0, "stock"), (1, "global-off"), (2, "removed"))
    need(all(max(abs(a - b) for a, b in zip(rows[i]["selected"], rows[i][name], strict=True))
             > 2 * TOLERANCE for i, name in controls), "negative intervals overlap accepted pixels")
    return dict(format="nodewerk.point-shadow-neutral-oracle", version=1, extent=list(EXTENT), tick=TICK,
                fixture_sha256=FIXTURE_SHA, source_sha256={k: digest(v) for k, v in raw.items()},
                absolute_rgb_tolerance=TOLERANCE, alpha=1, anchors=rows,
                rejected_controls=[dict(anchor=i, donor=name) for i, name in controls])


def compare(raw, arm, oracle):
    need(arm in ("stock", "selected") and len(raw) == FRAME_BYTES, "incomplete or unknown neutral frame")
    need(all(all(math.isfinite(v) and 0 <= v <= 1 for v in rgba) and rgba[3] == 1
             for rgba in struct.iter_unpack("<4f", raw)), "nonfinite, out-of-range or nonopaque frame")
    errors = []
    for row in oracle["anchors"]:
        x, y = row["pixel"]
        actual = struct.unpack_from("<4f", raw, (y * EXTENT[0] + x) * 16)[:3]
        error = max(abs(a - b) for a, b in zip(actual, row[arm], strict=True))
        need(error <= TOLERANCE, f"{arm} anchor {(x, y)} differs from frozen source RGB")
        errors.append(error)
    return dict(sha256=digest(raw), bytes=len(raw), checked_pixels=len(errors), max_rgb_error=max(errors))
