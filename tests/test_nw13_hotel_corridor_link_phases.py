"""E3.2d source-only: the two link returns below are ABSTRACT, not observed Windows builds."""
from dataclasses import replace
from pathlib import Path
import struct
import re
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import nw05_export
import nw13_artifact_measure as measure
from nw13 import hotel_corridor_link_phases as m
import test_nw13_hotel_corridor_build_join as joined
import test_nw13_hotel_corridor_direct_imports as imports
from test_nw13_hotel_corridor_arm_verify import source
from test_nw13_hotel_corridor_prelink_header import original, allow_fixture


def retain(scope, trace):
    return m.Archive(scope, "independent-retention", m.stamp(trace))


def model(source, original, slot="a", *, equal=False, recompile=False):
    key, v = joined._data(source, original, slot=slot)
    e, = v.enrollments
    p = m.original(e.pins)
    r = v.compiles[0].record
    shipped = v.deliveries[0].record
    reference = m.Reference(p, "independent-reference-link", imports.INVENTORY)
    bounds = b"".join(struct.pack("<6f", *(float(f[:-1]) for f in line.split(",")))
                      for line in re.findall(r"^\{([^}]+)\},?$", r.header_read.decode(), re.M))
    member = "film.obj:payload"
    bb = m.Span(member, 0, imports.raw(0x1400), 0x1400, 408)
    dx = m.Span(member, 408, imports.raw(0x1260), 0x1260, len(r.offline_dxil))
    header = p.build+"/ray/nw13_inline_ray_payload.h"
    c = m.Compile(p, 0, joined.TOOL, ("fixture-compiler", "/c", "film.cpp", "/I"+p.build+"/ray"),
                  r.sources, header, r.header_read, r.offline_dxil, member, bounds+r.offline_dxil)
    compiles = (c, replace(c, sequence=2)) if recompile else (c,)

    # Model both returns writing a single path (one mutable buffer). Capture bytes
    # at each return, not via a second lookup after it has been overwritten.
    n = len(shipped.pe)-len(shipped.nwp)-len(shipped.manifest)-nw05_export.EMBED_FOOTER_SIZE
    shared_output = bytearray(shipped.pe[:n])
    if not equal:
        shared_output[-1] ^= 1  # mapped contents/imports under comparison untouched
    pre = m.Link(p, 1, "preliminary", p.build+"/native/nw05-generated/nw05_generated_player.exe",
                 None, m.stamp(c), ((member, m.digest(c.obj)),), bb, dx, bytes(shared_output))
    shared_output[:] = shipped.pe[:n]
    final = replace(pre, sequence=3, phase="final", prior_link=m.stamp(pre),
                    compile_receipt=m.stamp(compiles[-1]), raw=bytes(shared_output))
    delivered = m.Delivery(p, m.stamp(final), shipped.pe, shipped.nwp, shipped.manifest)
    trace = m.Trace(compiles, pre, final, delivered)
    archive = retain(p, trace)
    enrolled = m.Authority(e.pins, c.tool, c.argv, m.digest(original.header),
                           m.stamp(reference), m.stamp(archive))
    return enrolled, trace, reference, archive


@pytest.fixture
def case(source, original, allow_fixture):
    return model(source, original)


def test_stock_independent_export_selects_both_original_roots_without_build_or_run(monkeypatch):
    # Exercise the actual reachable A/B router and _export up to its boundaries.
    # No graph IO, compilation, subprocess, smoke, output-file IO or GPU is called.
    selection = measure.evidence.select_lowering("dxr_inline_ray_query",
                        {"raytracing_tier":1.1, "highest_shader_model":"6_5"})
    graph = Path("fixtures/nw13/hotel_corridor.nwgraph")
    monkeypatch.setattr(measure.nw03_compiler, "load_graph", lambda p: graph if p == graph else pytest.fail())
    monkeypatch.setattr(measure, "film_memory_budget", lambda _: 1)
    headers = []
    def payload(g, path, dxc):
        assert g == graph and dxc == Path("no-dxc")
        headers.append(path)
        return {}
    monkeypatch.setattr(measure.nw13_film, "compile_inline_ray_payload", payload)

    class BothSeen(Exception):
        pass
    calls = []
    def boundary(g, out, *, settings, dxc_executable, cache_dir, audio_song_payload, film_optional_provenance):
        assert g == graph and audio_song_payload == b"song" and dxc_executable == "no-dxc"
        assert film_optional_provenance["profile_id"] == selection["profile_id"]
        calls.append((out, Path(settings.specialized_build_root), Path(settings.film_inline_ray_payload_dir)))
        if len(calls) == 2:
            raise BothSeen()
    monkeypatch.setattr(measure.nw05_export, "export_graph", boundary)
    with pytest.raises(BothSeen):
        measure._independent_observations(graph, Path("out/inline-ray"), Path("build/inline-ray"),
                Path("not-a-player"), Path("no-dxc"), b"song", (48, 27), selection=selection,
                revision="a"*40, build_workers=1)
    assert calls == [(Path(f"out/inline-ray/independent-{arm}"), Path(f"build/inline-ray/{arm}/native"),
                      Path(f"build/inline-ray/{arm}/ray")) for arm in "ab"]
    assert headers == [entry[2] for entry in calls]


@pytest.mark.parametrize("slot", ["a","b"])
@pytest.mark.parametrize("equal,recompile", [(False, False), (True, False), (True, True)])
def test_two_link_returns_and_full_overlay(source, original, allow_fixture, slot, equal, recompile):
    e,t,r,a = model(source, original, slot, equal=equal, recompile=recompile)
    assert (t.preliminary.raw == t.final.raw) is equal and t.final.output_path == t.preliminary.output_path
    assert (t.final.compile_receipt != t.preliminary.compile_receipt) is recompile
    assert m.observe(e,t,r,a) is m.Result.ABSTRACT_PHASE_MODEL_ONLY
    with pytest.raises(TypeError):
        bool(m.observe(e,t,r,a))


@pytest.mark.parametrize("ref,archive", [(False, False), (True, False), (False, True)])
def test_honest_missing_is_not_success(case, ref, archive):
    e,t,r,a = case
    assert m.observe(e,t,r if ref else None,a if archive else None) is m.Result.UNAVAILABLE


@pytest.mark.parametrize("field,value", [
    ("variant","common"), ("variant","fallback"), ("variant","inspection"), ("variant","scene-probe"),
    ("output","inline-ray/independent-b"), ("build","inline-ray/b"), ("profile","common"),
])
def test_wrong_role_before_missing_authorities(case, field, value):
    e,t,_,_ = case
    c, = t.compiles
    bad = replace(c, scope=replace(c.scope, **{field:value}))
    assert m.observe(e,replace(t, compiles=(bad,)),None,None) is m.Result.INVALID


def test_equal_byte_other_arm_wrong_attempt_and_self_enrollment(case, source, original):
    e,t,r,a = case
    _,b,br,ba = model(source, original, "b")
    assert b.final.raw == t.final.raw and b.delivery.pe == t.delivery.pe
    assert m.observe(e,b,None,None) is m.Result.INVALID
    assert m.observe(e,t,br,None) is m.Result.INVALID
    assert m.observe(e,t,None,ba) is m.Result.INVALID
    old = replace(a, scope=replace(a.scope, key=replace(a.scope.key, attempt=a.scope.key.attempt+1)))
    assert m.observe(e,t,None,old) is m.Result.INVALID
    # Same symbol/ordinal inventory, but not the separately enrolled reference.
    candidate_ref = replace(r, producer="preliminary-dependencies", inventory=m.imp.decode(t.preliminary.raw))
    assert m.observe(e,t,candidate_ref,None) is m.Result.INVALID
    # Same DLL, changed ordinal or missing named symbol is not enough either.
    row, = r.inventory.normal
    wrong = replace(r, inventory=replace(r.inventory, normal=(replace(row, symbols=("MappedName",102)),)))
    assert m.observe(replace(e,reference_id=m.stamp(wrong)),t,wrong,None) is m.Result.INVALID


def with_final(t, final):
    # Keep downstream links internally consistent so controls reach the semantic check.
    return replace(t, final=final, delivery=replace(t.delivery, final_receipt=m.stamp(final)))


@pytest.mark.parametrize("change", ["wrong-member","truncated-bounds","truncated-dxil","shifted-bounds",
    "shifted-object","bad-rva","overlay-offset","duplicate-member","stale-object","old-phase",
    "preliminary-as-final","delivery-as-link","wrong-prefix","raw-as-delivery","bad-footer",
    "wrong-nwp","wrong-manifest","bad-include","wrong-command","different-tool","late-compile"])
def test_contradictions_precede_missing_authorities(case, change):
    e,t,_,_ = case
    l,d = t.final,t.delivery
    c, = t.compiles
    if change == "wrong-member": l = replace(l, bounds=replace(l.bounds,member="unselected-identical.obj"))
    if change == "truncated-bounds": l = replace(l, bounds=replace(l.bounds,size=404))
    if change == "truncated-dxil": l = replace(l, shader=replace(l.shader,size=l.shader.size-1))
    if change == "shifted-bounds": l = replace(l, bounds=replace(l.bounds,file_offset=l.bounds.file_offset+4,rva=l.bounds.rva+4))
    if change == "shifted-object": l = replace(l, shader=replace(l.shader,object_offset=407))
    if change == "bad-rva": l = replace(l, shader=replace(l.shader,rva=l.shader.rva+4))
    if change == "overlay-offset": l = replace(l, shader=replace(l.shader,file_offset=len(l.raw)))
    if change == "duplicate-member": l = replace(l, selected=l.selected*2)
    if change == "stale-object": l = replace(l, selected=((c.member, m.digest(c.obj+b"old")),))
    if change == "old-phase": l = replace(l, prior_link=None)
    if change == "preliminary-as-final": l = t.preliminary
    if change == "delivery-as-link": l = replace(l, raw=d.pe)
    if change == "wrong-prefix": d = replace(d, pe=nw05_export.embed_package(t.preliminary.raw,d.nwp,d.manifest))
    if change == "raw-as-delivery": d = replace(d, pe=l.raw)
    if change == "bad-footer": d = replace(d, pe=d.pe[:-1])
    if change == "wrong-nwp": d = replace(d,nwp=d.nwp+b"x")
    if change == "wrong-manifest": d = replace(d,manifest=d.manifest+b" ")
    if change == "bad-include": c = replace(c, include="inline-ray/b/ray/nw13_inline_ray_payload.h")
    if change == "wrong-command": c = replace(c,argv=("other",))
    if change == "different-tool": c = replace(c,tool="different")
    if change == "late-compile": c = replace(c,sequence=2)
    t = with_final(replace(t, delivery=d, compiles=(c,)),l)
    assert m.observe(e,t,None,None) is m.Result.INVALID


def test_retention_rejects_replaced_preliminary_snapshot_even_with_valid_final(case):
    e,t,r,a = case
    pre = replace(t.preliminary, raw=t.final.raw)
    wrong = with_final(replace(t, preliminary=pre), replace(t.final, prior_link=m.stamp(pre)))
    assert m.observe(e,wrong,r,a) is m.Result.INVALID


def test_ordered_pair_needs_both_origins_and_same_attempt(case, source, original):
    a = case
    b = model(source, original, "b")
    assert m.observe_pair(a,b) is m.Result.ABSTRACT_PHASE_MODEL_ONLY
    assert m.observe_pair(a,(*b[:3],None)) is m.Result.UNAVAILABLE
    assert m.observe_pair(a,a) is m.Result.INVALID
    assert m.observe_pair(b,a) is m.Result.INVALID
    e,t,r,_ = b
    old = replace(e.pins.key, run=e.pins.key.run+1)
    assert m.observe_pair(a,(replace(e,pins=replace(e.pins,key=old)),t,r,None)) is m.Result.INVALID
    same = replace(e.pins,build_origin_sha256=a[0].pins.build_origin_sha256)
    assert m.observe_pair(a,(replace(e,pins=same),t,r,None)) is m.Result.INVALID
