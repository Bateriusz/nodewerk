"""Portable controls, intentionally synthetic except for the actual stock-source plan."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import struct
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import nw03_compiler
import nw13_artifact_measure
import nw13_film
import nw13_history
from nw13 import hotel_corridor_transfer as tx


def digest(s):
    return hashlib.sha256(s.encode("ascii")).hexdigest()


def test_plan_independently_expanded_from_the_stock_film():
    source = ROOT / "fixtures/nw13/hotel_corridor.production.json"
    document = json.loads(source.read_bytes())
    inputs = (source, *(ROOT / document[k] for k in ("graph", "geometry", "scene", "song")))

    def blob(path):
        raw = path.read_bytes()
        return hashlib.sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest()

    assert tuple(map(blob, inputs)) == tx.SOURCE_BLOBS
    graph = nw03_compiler.load_graph(inputs[1])
    _, _, _, scene, settings, _ = nw13_film.read_film(graph, graph.nodes["film"])
    timing, onsets = nw13_film.film_timing(scene, settings)
    raster = tuple(document["rendering"][k] for k in ("width", "height"))
    assert raster == (48, 27) and tx.FRAME_BYTES == raster[0] * raster[1] * 16
    assert nw13_history.read_feedback(graph).weight > 0
    ticks = sorted({*document["fixed_ticks"], *onsets,
                    *(e["presentation_tick"] for e in timing.events
                      if e["kind"] in {"freeze", "resume", "cut", "reverse"})})
    probes = [(name, tick) for name, tick, _ in nw13_artifact_measure._probe_specs(graph, raster)]
    history = [("visible_previous_flash", onsets[0] + settings["flash"]["duration_ticks"]),
               ("clean_shot_cut", scene.cuts[0])]
    triples = [("first", arm, onsets[0]) for arm in ("dxr-a", "dxr-b")]
    variants = ["original", "original"]
    for phase, tick in [*(("fixed", t) for t in ticks), *probes, *history]:
        triples.extend((phase, arm, tick) for arm in ("common", "dxr-a"))
        variants.extend([("original" if phase == "fixed" else "zero-weight" if (phase, tick) in history
                          else phase)] * 2)
    golden = "a178e377fa4c3c303708c33fb28970f648e22b2c2d6eebe23346d29ff4801bb2"
    assert digest(json.dumps(triples, separators=(",", ":"))) == tx.MATRIX_SHA256 == golden
    assert len(triples) == 44 and len({*variants}) == 6
    expected = []
    for i, ((phase, arm, tick), variant) in enumerate(zip(triples, variants, strict=True)):
        t = timing.at(tick)
        expected.append((i, phase, arm, tick, f"{variant}/{arm}", t["action_tick"],
                         t["direction"], t["frozen"], t["generation"]))
    assert tuple(expected) == tx.PLAN
    assert len({k.slot for k in tx.PLAN}) == 13 and 44 * tx.FRAME_BYTES == 912384


# Illustrative positive control only: no measured or claimed Windows/RTX identity.
def samples():
    h = lambda s: digest("synthetic-control/" + s)
    git = lambda s: h(s)[:40]
    e = tx.Envelope(11, 12, git("head"), git("base"), git("merge"), (git("base"), git("head")),
                    git("tree"), tx.SOURCE_BLOBS, tx.MATRIX_SHA256, h("ci-plan"),
                    21, 1, 23, 24, h("archive"))
    builds = {}
    groups = []
    raw = struct.pack("<ffff", 0.125, 0.0, 0.375, 1.0) * (48 * 27)
    for keys in (tx.PLAN[:2], tx.PLAN[2:]):
        new, launches = [], []
        for key in keys:
            if key.slot not in builds:
                output = key.slot if key.slot != "original/dxr-b" else "original/dxr-a"
                b = tx.Build(key.slot, h("build/" + key.slot), *(h(output + "/" + k) for k in
                             ("pe", "nwp", "manifest", "consumed-program")), h("complete-song"))
                builds[key.slot] = b
                new.append(b)
            i = str(key.ordinal)
            launches.append(tx.Launch(key, builds[key.slot].origin_sha256, 100 + key.ordinal,
                                      h("child-session/" + i), h("command/" + i),
                                      hashlib.sha256(raw).hexdigest()))
        origins = tx.Expected(tuple(new), tuple(launches))
        delivery = tx.Submitted(origins.builds, origins.launches, (raw,) * len(keys))
        groups.extend((origins, delivery))
    return (e, e, *groups)


def change(t, index, value):
    return t[:index] + (value,) + t[index+1:]


def first_raw(parts, raw, *, authenticate=True):
    context, claim, first, submitted, *tail = parts
    b = first.launches[1]._replace(raw_sha256=hashlib.sha256(raw).hexdigest())
    rows = (first.launches[0], b)
    if authenticate:
        first = first._replace(launches=rows)
    submitted = submitted._replace(launches=rows, frames=(submitted.frames[0], raw))
    return context, claim, first, submitted, *tail


def test_equal_bytes_from_distinct_origins_versus_missing_parts():
    e, c, f, s, t, u = samples()
    assert tx.admit(e, c, f, s, t, u).status is tx.Status.INPUTS_ADMITTED
    assert tx.admit(e, c, f, s).status is tx.Status.INCOMPLETE_TAIL
    assert tx.admit(e, c, f, None, t, u).status is tx.Status.INCOMPLETE_FIRST
    assert tx.admit(e, c, f, s, t, u._replace(frames=u.frames[:-1])).status is tx.Status.INVALID_TAIL


class Unreadable:
    def __getattribute__(self, _): raise AssertionError("tail was touched")
    def __len__(self): raise AssertionError("tail was sized")
    def __iter__(self): raise AssertionError("tail was iterated")


def test_original_authenticated_one_ulp_survives_stop_after_b_and_unreadable_tail():
    parts = samples()
    old = parts[3].frames[1]
    new = struct.pack("<I", struct.unpack_from("<I", old)[0] + 1) + old[4:]
    assert abs(struct.unpack_from("<f", old)[0] - struct.unpack_from("<f", new)[0]) < 0.01
    altered = first_raw(parts, new)
    for tail in ((), (Unreadable(), Unreadable()), altered[4:]):
        result = tx.admit(*altered[:4], *tail)
        assert result == tx.Result(tx.Status.FIRST_AB_MISMATCH,
                                   tuple(hashlib.sha256(b).hexdigest() for b in (old, new)))
    assert tx.admit(*first_raw(parts, new, authenticate=False)).status is tx.Status.INVALID_FIRST


@pytest.mark.parametrize("channel,value", [(0, float("inf")), (1, -float("inf")), (2, float("nan")),
                                            (3, float("nan")), (3, 0.99999)])
def test_late_pixel_is_checked_even_on_an_authenticated_first_difference(channel, value):
    parts = samples()
    raw = bytearray(parts[3].frames[1])
    struct.pack_into("<f", raw, len(raw)-16+4*channel, value)
    assert tx.admit(*first_raw(parts, bytes(raw))).status is tx.Status.INVALID_FIRST


@pytest.mark.parametrize("field,bad", [
    ("repository_id", 9), ("pr", 23), ("head", "c"*40), ("base", "a"*40), ("tested_merge", "2"*40),
    ("parents", ("f"*40, "e"*40)), ("tested_tree", "5"*40), ("source_blobs", tuple(reversed(tx.SOURCE_BLOBS))),
    ("fixture_matrix_sha256", "0"*64), ("run", 22), ("attempt", 2), ("producer_job", 111),
    ("artifact_id", 12), ("artifact_sha256", "f"*64),
])
def test_foreign_context_cannot_masquerade_as_original_pair(field, bad):
    e, c, *parts = samples()
    assert tx.admit(e, c._replace(**{field: bad}), *parts).status is tx.Status.INVALID_FIRST


@pytest.mark.parametrize("field,bad", [("artifact_id", True), ("attempt", -1), ("run", 1 << 64),
                                          ("producer_job", 0), ("tested_tree", "A"*40),
                                          ("artifact_sha256", "f"*63), ("fixture_matrix_sha256", "e"*64),
                                          ("ci_plan_sha256", tx.MATRIX_SHA256), ("ci_plan_sha256", "A"*64),
                                          ("ci_plan_sha256", "0"*63),
                                          ("source_blobs", ("f"*40,)*5), ("parents", [])])
def test_even_consistent_noncanonical_context_is_invalid(field, bad):
    e, _, *rest = samples()
    e = e._replace(**{field: bad})
    assert tx.admit(e, e, *rest).status is tx.Status.INVALID_FIRST


@pytest.mark.parametrize("field", ["origin_sha256", "pe_sha256", "nwp_sha256", "manifest_sha256",
                                   "consumed_program_sha256", "audio_sha256"])
def test_claimed_and_expected_original_builds_must_be_independent_with_equal_products(field):
    e, c, f, s, *tail = samples()
    a, b = f.builds
    b = b._replace(**{field: a.origin_sha256 if field == "origin_sha256" else "f"*64})
    builds = (a, b)
    row = f.launches[1]._replace(build_origin_sha256=b.origin_sha256)
    rows = (f.launches[0], row)
    assert tx.admit(e, c, tx.Expected(builds, rows), tx.Submitted(builds, rows, s.frames),
                    *tail).status is tx.Status.INVALID_FIRST


def test_first_rejects_relabelled_launch_session_command_frame_and_slot():
    e, c, f, s, *tail = samples()
    a, b = s.launches
    for replacement in (b._replace(child_id=a.child_id), b._replace(child_session_sha256=a.child_session_sha256),
                        b._replace(build_origin_sha256=a.build_origin_sha256),
                        b._replace(key=b.key._replace(arm="dxr-a")), b._replace(child_id=False)):
        rows = (a, replacement)
        assert tx.admit(e, c, f._replace(launches=rows), s._replace(launches=rows),
                        *tail).status is tx.Status.INVALID_FIRST
    for field in ("command_sha256", "child_session_sha256", "raw_sha256"):
        assert tx.admit(e, c, f, s._replace(launches=(a, b._replace(**{field: "3"*64}))),
                        *tail).status is tx.Status.INVALID_FIRST


def test_immutable_records_frame_shape_and_bounded_tail_count():
    e, c, f, s, t, u = samples()
    a, b = s.frames
    class Impostor(bytes): pass
    for raw in (a[:-1], a+b"!", bytearray(a), memoryview(a), Impostor(a)):
        assert tx.admit(e, c, f, s._replace(frames=(raw, b)), t, u).status is tx.Status.INVALID_FIRST
    for supplied in (list(s.frames), Unreadable(), s.frames + (Unreadable(),)):
        assert tx.admit(e, c, f, s._replace(frames=supplied), t, u).status is tx.Status.INVALID_FIRST
    for supplied in (u.launches[:-1], u.launches[::-1], u.launches+(Unreadable(),),
                     change(u.launches, 17, u.launches[16])):
        assert tx.admit(e, c, f, s, t, u._replace(launches=supplied)).status is tx.Status.INVALID_TAIL
    assert tx.admit(e, c, f, s, t, u._replace(builds=u.builds[::-1])).status is tx.Status.INVALID_TAIL


def test_tail_authentication_covers_raw_bytes_and_all_typed_source_semantics():
    e, c, f, s, t, u = samples()
    idx = len(u.launches)-1
    row = u.launches[idx]
    for key in (row.key._replace(ordinal=0), row.key._replace(tick=0), row.key._replace(action_tick=192000),
                row.key._replace(slot="original/dxr-a"), row.key._replace(frozen=0),
                row.key._replace(direction=True), row.key._replace(generation=False)):
        rows = change(u.launches, idx, row._replace(key=key))
        assert tx.admit(e, c, f, s, t._replace(launches=rows), u._replace(launches=rows)).status is tx.Status.INVALID_TAIL
    for changes in (dict(child_id=f.launches[0].child_id),
                    dict(child_session_sha256=f.launches[0].child_session_sha256)):
        rows = change(u.launches, idx, row._replace(**changes))
        assert tx.admit(e, c, f, s, t._replace(launches=rows), u._replace(launches=rows)).status is tx.Status.INVALID_TAIL
    assert tx.admit(e, c, f, s, t, u._replace(frames=change(u.frames, idx, bytes(tx.FRAME_BYTES)))).status is tx.Status.INVALID_TAIL
    # Malformed NamedTuple produced outside its normal constructor must fail closed, not index past it.
    assert tx.admit(e, tuple.__new__(tx.Envelope, ()), f, s).status is tx.Status.INVALID_FIRST

def test_distinct_stock_ci_plan_binding_precedes_any_first_mismatch_or_tail(monkeypatch):
    # Exercise genuine planner IDs, not second copies of the fixture-matrix digest.
    # These use synthetic source identities and are not claimed as hosted runs.
    monkeypatch.syspath_prepend(str(ROOT / "tools/ci"))
    import product_plan
    e, _, first, submitted, tail, rest = samples()
    path = "tools/nw13/hotel_corridor_transfer.py"
    def plan(paths):
        return product_plan.make("pull_request", paths, e.tested_merge, e.tested_tree, e.base)["id"]
    ci, other = plan([path]), plan([path, "src/core/example.cpp"])
    assert len({ci, other, tx.MATRIX_SHA256}) == 3
    e = e._replace(ci_plan_sha256=ci)
    foreign = e._replace(ci_plan_sha256=other)
    assert tx.admit(e, e, first, submitted, tail, rest).status is tx.Status.INPUTS_ADMITTED
    assert tx.admit(e, e, first, submitted).status is tx.Status.INCOMPLETE_TAIL
    assert tx.admit(e, foreign, first, submitted, tail, rest).status is tx.Status.INVALID_FIRST
    # Same fixture, changed selection; an otherwise authentic original difference
    # cannot count against a foreign (or matrix-substituted) CI plan.
    old = submitted.frames[1]
    raw = struct.pack("<I", struct.unpack_from("<I", old)[0] + 1) + old[4:]
    _, _, f, s = first_raw((e, e, first, submitted), raw)
    for claim, status in ((e, tx.Status.FIRST_AB_MISMATCH), (foreign, tx.Status.INVALID_FIRST),
                          (e._replace(ci_plan_sha256=tx.MATRIX_SHA256), tx.Status.INVALID_FIRST)):
        assert tx.admit(e, claim, f, s, Unreadable(), Unreadable()).status is status
