"""Disposable, byte-pinned ordinary inputs for the approved NW-45 contrast."""
from copy import deepcopy
from dataclasses import fields, replace
from pathlib import Path

import film_role_demand as demands
import nw20_whole_film as whole
import nw45_point_shadow_native as prior
import nw45_relief_observer as observer

legacy, authority = observer.legacy, observer.authority
ROOT, need, digest = observer.ROOT, observer.need, observer.digest
ROLE = "nw45-relief-causal-contrast-v1"
SELECTOR = "tests/pr_focused/nw45_relief_contrast_focus.py::test_legacy_and_matched_neutral_windows"
ANCESTOR = "f1b26826229ab4d00cb7b56678058641381d322a"
ARMS = ("historical-one-wall-v3", "neutral-v3-matched", "neutral-v4-original")
EXTENT = (160, 90)
SOURCE = {
    ARMS[0]: ("room-after.nwgraph", 3899, "8671026a795efbd18895f43812afbd9d0004da88cfbbca0411b3b09fc8913f7a", 540000),
    ARMS[1]: ("source.nwgraph", 12493, "c176fb64f916dd8e3cab93855ec9c1c757bad5f54c24a4bf745b677f5f55c7eb", 0),
    ARMS[2]: ("source.nwgraph", 14156, "1bc4d5abc683c586230245f32e9e4edba1f40dd62f17f5f167f405bfc48da6fb", 0),
}
ORIGINAL_PACKAGES = {
    ARMS[0]: (50310, "d793e5156d85ff3fad01b55ba3ec964a1a09425d2704e14c20dd735eb8731d6b"),
    ARMS[2]: (119490, "aa5121c8fbb8c0b8b09b006e41e0c87a5a86d0241bd478d38e1cbe1641404b53"),
}
DISPOSABLE = {SELECTOR.split("::")[0],
              "tools/ci/pr_focused/nw45_relief_contrast.py",
              "tools/ci/pr_focused/nw45_relief_contrast_source.py"}


def frozen_roi():
    raw = (ROOT / legacy.ISOLATED_ROI_PATH).read_bytes()
    roi = legacy.frozen_wall_roi(raw)
    need(roi["extent"] == list(EXTENT) and roi["tick"] == SOURCE[ARMS[0]][3]
         and roi["point_count"] == len(roi["rows"]) == 8
         and roi["absolute_rgb_tolerance"] == .005 and roi["alpha"] == 1,
         "historical baseline comparator differs")
    return raw, roi


def sources():
    live = (ROOT / authority.SOURCE).read_bytes()
    need(digest(live) == authority.RELIEF_SHA, "frozen live source changed")
    original = authority.historical_projection(authority.prior_gallery(live))
    baseline = legacy.isolated_wall_source(original, "after", frozen_roi()[1])
    v4 = observer.neutral_source()
    _, _, scene, production = legacy.parsed(v4)
    matched = deepcopy(production)
    solid = matched["solid_surface"]
    need(solid["version"] == 4 and len(solid["materials"]) == 16,
         "neutral relief inventory differs")
    removed = {key: value.pop("rounded_relief") for key, value in solid["materials"].items()}
    solid["version"] = 3
    v3 = legacy.rewrite(v4, {"  param production": legacy.encode(legacy.encode(matched))})
    _, _, actual_scene, actual_production = legacy.parsed(v3)
    need(actual_scene == scene and actual_production == matched, "matched source changed unrelated data")
    restored = deepcopy(matched)
    restored["solid_surface"]["version"] = 4
    for key, value in removed.items():
        restored["solid_surface"]["materials"][key]["rounded_relief"] = value
    need(restored == production and legacy.rewrite(v3, {
        "  param production": legacy.encode(legacy.encode(restored))}) == v4,
        "neutral material change is not exactly reversible")
    result = dict(zip(ARMS, (baseline, v3, v4), strict=True))
    for arm, raw in result.items():
        _, size, sha, _ = SOURCE[arm]
        need(len(raw) == size and digest(raw) == sha, "frozen contrast source changed: " + arm)
    return result


def build_lowerings(directory):
    result = {}
    for arm, raw in sources().items():
        basename, _, _, tick = SOURCE[arm]
        folder = Path(directory) / arm
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / basename
        if path.exists():
            need(path.read_bytes() == raw, "received contrast source differs: " + arm)
        else:
            path.write_bytes(raw)
        doc, film = legacy.observer_source(path)
        atlas = whole.overlay_atlas(film, EXTENT, observer=True)
        lower = whole.lower_program(doc, film, atlas, EXTENT, observer=True)
        roles = demands.resolve(lower[3], lower[5], tuple(demands.authored_cues(film)),
                                known_markers=demands.known_material_markers())
        cue, = film.clips
        need(tuple(s.entry_point for s in lower[5]) == observer.ENTRIES
             and tuple(r.entry for r in roles) == ("FilmPrepare", "FilmRefit", "CSMain")
             and [i.operands[0].value for i in lower[3] if i.opcode == "frame.present"] == [whole.OUTPUT]
             and cue.start == cue.local_start == 0 and cue.start <= tick < cue.end
             and atlas[4:8] == bytes(4), "contrast is not the ordinary single-cue schedule")
        result[arm] = (doc, film, atlas, lower)
    left, right = (result[a] for a in ARMS[1:])
    need(left[1].score == right[1].score and left[2] == right[2]
         and left[3][:5] == right[3][:5], "neutral pair changed a nonshader lowering or score")
    return result


def verify_packages(directory, lowered):
    """Source-derived typed admission plus exact old bytes and fixed peer code."""
    need(tuple(lowered) == ARMS, "contrast package order differs")
    models, identities = {}, {}
    for arm, arguments in lowered.items():
        path = Path(directory) / arm / "scene.nwp"
        raw = path.read_bytes()
        if arm in ORIGINAL_PACKAGES:
            need((len(raw), digest(raw)) == ORIGINAL_PACKAGES[arm],
                 "regenerated package differs from its preserved original: " + arm)
        models[arm] = prior.verify_observer(raw, *arguments)
        identities[arm] = dict(bytes=len(raw), sha256=digest(raw), source_sha256=SOURCE[arm][2])
    left, right = (models[a] for a in ARMS[1:])
    for field in fields(left):
        if field.name not in {"capability", "shaders"}:
            need(getattr(left, field.name) == getattr(right, field.name),
                 "neutral package changed nonshader field: " + field.name)
    for field in fields(left.capability):
        if field.name not in {"compiler_fingerprint", "profile_fingerprint"}:
            need(getattr(left.capability, field.name) == getattr(right.capability, field.name),
                 "neutral executable capability changed: " + field.name)
    peers = []
    for a, b in zip(left.shaders, right.shaders, strict=True):
        need(replace(a, blob=b"") == replace(b, blob=b""), "neutral shader record metadata changed")
        if a.entry_point == "CSMain":
            need(a.blob != b.blob, "neutral primary material program did not change")
        else:
            need(a.blob == b.blob, "neutral peer Windows DXIL differs: " + a.entry_point)
            peers.append(dict(entry=a.entry_point, bytes=len(a.blob), sha256=digest(a.blob)))
    need([p["entry"] for p in peers] == ["FilmPrepare", "FilmRefit", "FilmCompose"],
         "neutral fixed peer inventory differs")
    return dict(packages=identities, peers=peers, source_inverse_exact=True,
                nonshader_fields_equal=True, executable_capability_equal=True,
                shader_record_metadata_equal=True), models


def baseline_pixels(path):
    result = legacy.wall_pixel_result(Path(path).read_bytes(), "after", frozen_roi()[1])
    return {**result, "comparator_sha256": legacy.ISOLATED_ROI_SHA,
            "absolute_rgb_tolerance": .005, "alpha": 1}
