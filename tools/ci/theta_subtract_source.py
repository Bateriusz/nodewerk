"""Historical PR 237 Theta source inputs and fade-comparison programs.

Run from that proof's recorded revision. The source-difference oracle binds
the subtract-only adoption and cannot be applied to later geometry changes.
"""

from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import shutil
from struct import Struct

import film_screen_layers as screen
import nw03_compiler as compiler
import nw13_audio as audio
import nw20_composition as composition
import nw20_whole_film as whole
import nwp_package as nwp
import production_distribution as distribution

ROOT = distribution.ROOT
BASELINE = "0c9d0fa0e133cd78ebdd42ff931b06f904fbda06"
EXTENT = (1920, 1080)
ENDPOINT = 65280
WINDOWS = (
    (17, "counterorbit", 62, 64, False),
    (18, "grid_cascade", 64, 66, True),
    (16, "grid_cascade", 78, 80, False),
    (15, "red_wells", 80, 82, True),
    (72, "red_wells", 110, 112, False),
    (71, "interlock", 112, 114, True),
    (75, "interlock", 126, 128, False),
    (74, "tripod_array", 128, 130, True),
    (77, "tripod_array", 158, 160, False),
    (76, "orbital_transit", 160, 162, True),
)
ACTIVE = {1304348: ("counterorbit", 302608), 3370435: ("orbital_transit", 31304)}
NEUTRAL = {1040000: ("counterorbit", 38260), 4215653: ("orbital_transit", 876522)}


def need(condition, reason):
    if not condition:
        raise ValueError("Theta subtract: " + reason)


def target(revision):
    item, = (row for row in distribution.catalog(ROOT, revision) if row["id"] == "sample.theta")
    need(item["graph"] == "samples/theta/theta.nwgraph", "foreign source target")
    return item


def stage(scratch, revision):
    scratch.mkdir(parents=True, exist_ok=True)
    projects = {}
    for label, commit in (("before", BASELINE), ("linked", revision)):
        planned = target(commit)
        if label == "linked":
            distribution.verify_checkout_sources(ROOT, [planned])
        folder = scratch / label
        folder.mkdir()
        distribution.stage_sources(ROOT, planned, folder)
        distribution.verify_sources(ROOT, planned, folder)
        projects[label] = distribution.film_source(planned, folder)
    return projects


def film(path):
    document = compiler.load_graph(path)
    return document, composition.read(document)


def production_line(path):
    raw = path.read_bytes()
    prefix = b"  param production "
    line, = (line for line in raw.splitlines() if line.startswith(prefix))
    return raw, line, json.loads(json.loads(line.removeprefix(prefix)))


def active_clip(program, tick):
    cue, = (cue for cue in program.clips if cue.start <= tick < cue.end)
    return cue, tick - cue.start + cue.local_start


def check_sources(projects):
    old, current = (projects[name].parent for name in ("before", "linked"))
    names = {path.name for path in old.iterdir()}
    need(names == {path.name for path in current.iterdir()}, "source closure members differ")
    changed = {child + ".nwgraph" for _, child, *_ in WINDOWS} | {"README.md", "timeline.json"}
    need({name for name in names if (old / name).read_bytes() != (current / name).read_bytes()} == changed,
         "unexpected source closure difference")
    before_doc, before = film(projects["before"])
    current_doc, after = film(projects["linked"])
    need(before_doc.source_text == current_doc.source_text and before.score == after.score
         and before.end == after.end == 6010435 and len(after.clips) == 11 and len(after.titles) == 2,
         "master clock, score or title inventory changed")
    old_ledger, ledger = (json.loads((folder / "timeline.json").read_bytes()) for folder in (old, current))
    before_events = old_ledger["transition_source"]["events"]
    events = ledger["transition_source"]["events"]
    need(events[:len(before_events)] == before_events and len(events) == len(before_events) + len(WINDOWS),
         "historical transition rows differ")
    effects, previous_layers, bounds = {}, {}, {}
    for name in changed - {"README.md", "timeline.json"}:
        child = Path(name).stem
        left, line_a, old_settings = production_line(old / name)
        right, line_b, new_settings = production_line(current / name)
        prior = old_settings.pop("screen_layers", {"layers": []})
        binding = new_settings.pop("screen_layers")
        need(left.replace(line_a, b"", 1) == right.replace(line_b, b"", 1)
             and old_settings == new_settings and binding["version"] == 2
             and binding["layers"][:-1] == prior["layers"], "unrelated child edit: " + child)
        document = compiler.load_graph(current / name)
        duration = json.loads(document.nodes["film"].params["scene"][0])["duration_ticks"]
        layer = screen.parse(binding, duration)[-1]
        need(layer.blend == "subtract" and layer.rect == (0, 0, screen.Q, screen.Q)
             and layer.base == (0, 0, 0) and layer.interpolation == "linear", "invalid full-screen fade: " + child)
        effects[child], previous_layers[child], bounds[child] = layer, prior["layers"], duration
    need([row["blend"] for row in previous_layers["orbital_transit"]] == ["multiply", "add"]
         and all(not rows for child, rows in previous_layers.items() if child != "orbital_transit"),
         "stock Screen order differs")
    groups = {child: [] for child in effects}
    float32 = Struct("<f")

    def f32(value):
        return float32.unpack(float32.pack(value))[0]

    maximum = active_count = wrong_count = 0
    for event, (identifier, child, beat_lo, beat_hi, incoming) in zip(events[len(before_events):], WINDOWS, strict=True):
        a, b = ((beat * 480000 + 22) // 23 for beat in (beat_lo, beat_hi))
        cue, lo = active_clip(after, a)
        last_cue, last = active_clip(after, b - 1)
        hi = last + 1
        need(cue == last_cue and cue.target == child + ".nwgraph"
             and (lo == 0 if incoming else hi == bounds[child])
             and (event["event"], event["child"], event["beats"], event["samples"], event["local_samples"], event["ops"])
             == (identifier, child, [beat_lo, beat_hi], [a, b], [lo, hi],
                 [524, 516, 492] if incoming else [529, 515, 493]), "wrong source event or local clock")
        begin, end = (ENDPOINT, 0) if incoming else (0, ENDPOINT)
        groups[child].append((lo, hi, begin, end))
        span = b - a
        source_span = 480000 * (beat_hi - beat_lo)
        for i in range(span):
            numerator = 23 * (a + i) - 480000 * beat_lo
            if incoming:
                numerator = source_span - numerator
            expected = (begin * span + (end - begin) * i) // (256 * span)
            actual = effects[child].codes(lo + i)
            need(actual == (expected,) * 3, "authored active phase differs")
            ideal = 255 * numerator // source_span
            modeled = int(f32(f32(f32(numerator) / f32(source_span)) * 255))
            maximum = max(maximum, abs(expected - ideal), abs(expected - modeled))
            wrong = min(255, 256 * (span - i if incoming else i) // span)
            wrong_count += wrong != expected
        active_count += span
    neutral_count = 0
    for child, ranges in groups.items():
        effect = effects[child]
        pairs = sorted((tick, (offset,) * 3) for lo, hi, begin, end in ranges
                       for tick, offset in ((lo, begin), (hi, end)))
        need(list(zip(effect.ticks, effect.offsets, strict=True)) == pairs, "extra or shifted Q16 keys: " + child)
        for tick in range(bounds[child]):
            if all(not lo <= tick < hi for lo, hi, _, _ in ranges):
                need(effect.codes(tick) == (0, 0, 0), "nonzero neutral tick: " + child)
                neutral_count += 1
    need(maximum <= 1 and active_count == 417390 and wrong_count == 208680, "source phase or wrong endpoint control differs")
    samples = {}
    for master, (child, tick) in {**ACTIVE, **NEUTRAL}.items():
        cue, actual = active_clip(after, master)
        result = effects[child].codes(tick)
        titles = [row for row in after.titles if row.start <= master < row.end]
        need(cue.target == child + ".nwgraph" and actual == tick and
             (titles[0].node if titles else None) == ("flash_cross_cut" if master == 1040000 else None),
             "wrong native probe cue or title")
        need((0 < result[0] < 255 if master in ACTIVE else result == (0, 0, 0)), "wrong native probe factor")
        if master == 4215653:
            orb = screen.parse({"version": 1, "layers": previous_layers[child]}, bounds[child])
            need(any(orb[1].codes(tick)), "Orbital probe misses its active legacy Screen layer")
        samples[str(master)] = result[0]
    return {"active_ticks": active_count, "neutral_ticks": neutral_count, "maximum_code_error": maximum,
            "wrong_endpoint_ticks": wrong_count, "probe_codes": samples}


def reject_source_donors(projects, scratch):
    current = projects["linked"]
    isolated = scratch / "source-controls"
    shutil.copytree(current.parent, isolated)
    controls = {**projects, "linked": isolated / current.name}
    ledger = isolated / "timeline.json"
    raw_ledger = ledger.read_bytes()
    changed = json.loads(raw_ledger)
    tail = changed["transition_source"]["events"][-len(WINDOWS):]
    tail[0]["local_samples"][0] += 1
    orb = isolated / "orbital_transit.nwgraph"
    raw_orb, line, production = production_line(orb)
    layer_order = production["screen_layers"]["layers"]
    layer_order[0], layer_order[1] = layer_order[1], layer_order[0]
    serialized = json.dumps(json.dumps(production, ensure_ascii=False, separators=(",", ":")), ensure_ascii=False)
    wrong_order = raw_orb.replace(line, b"  param production " + serialized.encode(), 1)
    for path, good, donor, reason in (
            (ledger, raw_ledger, json.dumps(changed).encode(), "wrong source event or local clock"),
            (orb, raw_orb, wrong_order, "unrelated child edit: orbital_transit")):
        path.write_bytes(donor)
        try:
            check_sources(controls)
        except ValueError as exc:
            need(reason in str(exc), "source donor failed for an unrelated reason")
        else:
            raise ValueError("Theta subtract: accepted authored timing or layer order donor")
        finally:
            path.write_bytes(good)
    return ["shifted-local-event", "reversed-orbital-screen"]


def direct_project(source, folder, *, donor=False):
    """Use a private one-child ordinary composition and a full local clock."""
    folder.mkdir()
    raw, line, settings = production_line(source)
    if donor:
        for key in settings["screen_layers"]["layers"][-1]["offset_track"]["keys"]:
            if key["value_q16"] == [ENDPOINT] * 3:
                key["value_q16"] = [65536] * 3
        serialized = json.dumps(json.dumps(settings, separators=(",", ":"), ensure_ascii=False), ensure_ascii=False)
        raw = raw.replace(line, b"  param production " + serialized.encode(), 1)
    child = compiler.load_graph(source)
    duration = json.loads(child.nodes["film"].params["scene"][0])["duration_ticks"]
    (folder / source.name).write_bytes(raw)
    score = {"format": audio.FORMAT, "version": 2, "tick_rate_hz": 48000, "duration_ticks": duration,
             "instruments": [{"id": "clock", "gain": 0}],
             "tracks": [{"id": "marker", "bus": "music", "notes": [
                 {"instrument": "clock", "tick": 0, "duration": 24, "frequency_millihz": 330000, "velocity": 0}]}]}
    (folder / "clock.song.json").write_text(json.dumps(score), encoding="utf-8")
    graph = folder / "direct.nwgraph"
    graph.write_text(f"""nwgraph 1
profile {nwp.COMMON_PROFILE_ID} {nwp.COMMON_REQUIREMENTS_DIGEST}
node clock nw.film.clock@1.0.0 frequency=initialization residency=logical
node start nw.film.clip_begin@1.0.0 frequency=initialization residency=logical
node child nw.film.clip@1.0.0 frequency=initialization residency=logical
  param production {source.name}
  param duration {duration}
  param local_start 0
  param label "{source.stem}"
  input previous start.out
node titles nw.film.title_begin@1.0.0 frequency=initialization residency=logical
node score nw.film.score@1.0.0 frequency=initialization residency=logical
  param source clock.song.json
  param sha256 {sha256(audio.compile_to_nwas(score)).hexdigest()}
node direct nw.film.compose@1.0.0 frequency=initialization residency=logical
  input clock clock.out
  input clips child.out
  input titles titles.out
  input score score.out
""", encoding="utf-8", newline="\n")
    return graph


def lower(path, extent=EXTENT):
    document, plan = film(path)
    return plan, whole.lower_program(document, plan, whole.overlay_atlas(plan, extent), extent)


def wrong_endpoint_program(master, folder):
    _, plan = film(master)
    index, = (i for i, cue in enumerate(plan.clips) if cue.target == "counterorbit.nwgraph")
    cue = plan.clips[index]
    donor = direct_project(master.with_name(cue.target), folder, donor=True)
    changed = replace(cue, graph=donor.with_name(cue.target).read_text(encoding="utf-8"))
    _, _, shaders, _ = whole.scene_program(changed, index, 16 + index, 1, EXTENT,
        near_first=False, height_cache=False, pre_height_cache=False, portable_scene=True)
    selected, = (shader for shader in shaders if shader.entry_point == "CSMain")
    return selected
