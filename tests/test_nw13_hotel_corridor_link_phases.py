"""E3.2d source-only: the two link returns below are ABSTRACT, not observed Windows builds."""
from dataclasses import replace
from pathlib import Path
import struct
import json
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


def model(source, original, slot="a", *, equal=False, recompile=False, pre_edit=bytes, final_edit=bytes,
          tool=joined.TOOL, argv_extra=(), final_recipe=None):
    key, v = joined._data(source, original, slot=slot)
    e, = v.enrollments
    p = m.original(e.pins)
    r = v.compiles[0].record
    shipped = v.deliveries[0].record
    bounds = b"".join(struct.pack("<6f", *(float(f[:-1]) for f in line.split(",")))
                      for line in re.findall(r"^\{([^}]+)\},?$", r.header_read.decode(), re.M))
    member = "film.obj:payload"
    bb = m.Span(member, 0, imports.raw(0x1400), 0x1400, 408)
    dx = m.Span(member, 408, imports.raw(0x1260), 0x1260, len(r.offline_dxil))
    header = p.build+"/ray/nw13_inline_ray_payload.h"
    c = m.Compile(p, 0, tool, ("fixture-compiler", "/c", "film.cpp", "/I"+p.build+"/ray", *argv_extra),
                  r.sources, header, r.header_read, r.offline_dxil, member, bounds+r.offline_dxil)
    final_recipe = final_recipe or m.digest(b"fixture final linker / selected member / effective flags")
    pre_recipe = m.digest(b"fixture preliminary recipe")
    reference = m.Reference(p, "independent-reference-link", imports.INVENTORY,
                            e.reference_origin,c.tool,c.argv,final_recipe)
    compiles = (c, replace(c, sequence=2)) if recompile else (c,)

    # Separate recorder oracle, pre-enrolled from the controlled fixture recipe,
    # never from submitted Link bytes, an embedded delivery or a refreshed Archive.
    # This models a recorder, not evidence that a Windows linker actually ran.
    fixed = imports.fixture()
    fixed[bb.file_offset:bb.file_offset+bb.size] = bounds
    fixed[dx.file_offset:dx.file_offset+dx.size] = r.offline_dxil
    pre_bytes = bytearray(fixed)
    if not equal:
        pre_bytes[-1] ^= 1
    # Stable comparable fixture principal IDs, not build/path origins. The
    # trusted driver enrolls principals before constructing submission or delivery.
    ids = {x:m.digest(("fixture-principal/"+x).encode()) for x in ("record-"+slot,"submit-"+slot,"package-"+slot)}
    recorder, submitter, packager = (ids[x+"-"+slot] for x in ("record","submit","package"))
    recorded_path = bytearray()  # a second simulated same-path linker, owned by the recorder
    def capture(phase, seq, recipe):
        snapshot = bytes(recorded_path)
        return m.RawReturn(p, phase, seq, recorder, "successful-link-return-before-packaging",
                           c.tool, c.argv, recipe, p.build+"/native/nw05-generated/nw05_generated_player.exe",
                           len(snapshot), m.digest(snapshot))
    recorded_path[:] = pre_edit(bytes(pre_bytes))
    before = capture("preliminary",1,pre_recipe)
    recorded_path[:] = final_edit(bytes(fixed))
    after = capture("final",3,final_recipe)
    returns = (before,after)
    anchors = tuple(map(m.stamp, returns))

    # Model both returns writing a single path (one mutable buffer). Capture bytes
    # at each return, not via a second lookup after it has been overwritten.
    n = len(shipped.pe)-len(shipped.nwp)-len(shipped.manifest)-nw05_export.EMBED_FOOTER_SIZE
    shared_output = bytearray(shipped.pe[:n])
    if not equal:
        shared_output[-1] ^= 1  # mapped contents/imports under comparison untouched
    pre = m.Link(p, 1, "preliminary", p.build+"/native/nw05-generated/nw05_generated_player.exe",
                 None, m.stamp(c), ((member, m.digest(c.obj)),), bb, dx, pre_edit(bytes(shared_output)),pre_recipe)
    shared_output[:] = shipped.pe[:n]
    final = replace(pre, sequence=3, phase="final", prior_link=m.stamp(pre),
                    compile_receipt=m.stamp(compiles[-1]), raw=final_edit(bytes(shared_output)),recipe=final_recipe)
    # As in stock export_graph, specialize the ordinary dependency list after
    # the preliminary link and serialize using the stock manifest writer.
    metadata = json.loads(shipped.manifest)
    metadata["retained"]["dependencies"] = nw05_export._pe_runtime_dependencies(pre.raw)
    metadata["dependencies_source"] = "specialized-pe-imports"
    nw05_export._refresh_manifest_sha256(metadata)
    manifest = nw05_export.optimizer.manifest_bytes(metadata)
    embedded = nw05_export.embed_package(final.raw, shipped.nwp, manifest)
    delivered = m.Delivery(packager, p, m.stamp(final), embedded, shipped.nwp, manifest)
    pins = replace(e.pins, pe_sha256=m.digest(embedded), manifest_sha256=m.digest(manifest))
    trace = m.Trace(submitter, compiles, pre, final, delivered)
    archive = retain(p, trace)
    enrolled = m.Authority(pins, c.tool, c.argv, m.digest(original.header),
                           final_recipe, pre_recipe, recorder, submitter, packager, anchors, returns, e.reference_origin, m.stamp(reference), m.stamp(archive))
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


def _retained_case(e, t, r, *, pre=None, final=None, compiles=None, manifest=None):
    """Refresh dependent fixture receipts, not the independent reference under test."""
    pre = t.preliminary if pre is None else pre
    final = replace(t.final if final is None else final, prior_link=m.stamp(pre))
    manifest = t.delivery.manifest if manifest is None else manifest
    shipped = nw05_export.embed_package(final.raw, t.delivery.nwp, manifest)
    delivery = replace(t.delivery, pe=shipped, manifest=manifest, final_receipt=m.stamp(final))
    trace = replace(t, preliminary=pre, final=final, delivery=delivery,
                    compiles=t.compiles if compiles is None else compiles)
    archive = retain(delivery.scope, trace)
    return (replace(e, pins=replace(e.pins,pe_sha256=m.digest(shipped),
                    manifest_sha256=m.digest(manifest)),archive_id=m.stamp(archive)),
            trace,r,archive)


@pytest.mark.parametrize("change", ["toolchain", "compile-argv", "final-recipe"])
def test_reference_must_match_effective_candidate_not_just_equal_imports(case, change, source, original):
    e,t,r,_ = case
    c, = t.compiles
    if change == "toolchain":
        c = replace(c,tool=m.digest(b"another fixture toolchain"))
    if change == "compile-argv":
        c = replace(c,argv=(*c.argv,"/DANOTHER_CONFIG"))
    recipe = m.digest(b"another fixture link recipe") if change == "final-recipe" else e.final_recipe
    # The independent raw recorder genuinely observed the changed build fixture.
    updated = model(source,original,tool=c.tool,argv_extra=c.argv[len(e.argv):],final_recipe=recipe)
    after = (replace(updated[0],reference_id=e.reference_id),updated[1],r,updated[3])
    assert m.observe(*after) is m.Result.INVALID
    # Fresh correctly matched independent reference restores only limited model success.
    rr = replace(r,tool=c.tool,compile_argv=c.argv,final_recipe=recipe)
    assert m.observe(replace(after[0],reference_id=m.stamp(rr)),after[1],rr,after[3]) is m.Result.ABSTRACT_PHASE_MODEL_ONLY


def test_final_link_itself_and_separate_reference_origin(case):
    e,t,r,a = case
    assert m.observe(*_retained_case(e,t,r,final=replace(t.final,recipe=m.digest(b"wrong final")))) is m.Result.INVALID
    wrong = replace(r,origin=m.digest(b"unprescribed reference source"))
    assert m.observe(replace(e,reference_id=m.stamp(wrong)),t,wrong,a) is m.Result.INVALID
    self_ref = replace(r,origin=t.final.scope.origin)
    assert m.observe(replace(e,reference_id=m.stamp(self_ref),reference_origin=self_ref.origin),t,self_ref,a) is m.Result.INVALID


def test_preliminary_vs_final_use_stock_ordinary_dll_set_not_full_inventory(case,source,original):
    e,t,r,_ = case
    pre = t.preliminary
    # The supported synthetic PE has the same named import in ordinary and delay tables.
    raw = pre.raw.replace(b"MappedName",b"Other_Name")
    assert m.imp.decode(raw) != r.inventory
    assert nw05_export._pe_runtime_dependencies(raw) == nw05_export._pe_runtime_dependencies(t.final.raw)
    assert m.observe(*model(source,original,pre_edit=lambda x:x.replace(b"MappedName",b"Other_Name"))) is m.Result.ABSTRACT_PHASE_MODEL_ONLY
    # Changing the ordinary DLL breaks stock compatibility. The same DLL with different
    # final symbols instead passes stock's comparison, then fails the independent comparison.
    dll = pre.raw.replace(b"Static.dll",b"WrongX.dll")
    assert nw05_export._pe_runtime_dependencies(dll) != nw05_export._pe_runtime_dependencies(t.final.raw)
    assert m.observe(*model(source,original,pre_edit=lambda x:x.replace(b"Static.dll",b"WrongX.dll"))) is m.Result.INVALID
    final = replace(t.final,raw=t.final.raw.replace(b"MappedName",b"Other_Name"))
    assert m.observe(*model(source,original,final_edit=lambda x:x.replace(b"MappedName",b"Other_Name"))) is m.Result.INVALID


@pytest.mark.parametrize("phase", ["preliminary", "final"])
@pytest.mark.parametrize("case_type", ["whole", "checksum", "version", "cut-footer", "no-footer", "package-prefix"])
def test_recognizable_delivery_not_raw_even_when_extractor_rejects(case, phase, case_type):
    e,t,r,_ = case
    link = getattr(t,phase)
    delivered = nw05_export.embed_package(link.raw,t.delivery.nwp,t.delivery.manifest)
    if case_type == "checksum":
        delivered = delivered[:-1]+bytes([delivered[-1]^1])
    elif case_type == "version":
        at = len(delivered)-nw05_export.EMBED_FOOTER_SIZE+len(nw05_export.EMBED_MAGIC)
        delivered = delivered[:at]+bytes([delivered[at]^1])+delivered[at+1:]
    elif case_type == "cut-footer":
        delivered = delivered[:-3]
    elif case_type == "no-footer":
        delivered = delivered[:-nw05_export.EMBED_FOOTER_SIZE]
    elif case_type == "package-prefix":
        delivered = link.raw+m.nwp_package.MAGIC[:4]
    if case_type != "whole":
        with pytest.raises(nw05_export.ExportError):
            nw05_export.extract_embedded_package(delivered)
    changed = {"pre" if phase == "preliminary" else "final": replace(link,raw=delivered)}
    ee,tt,rr,aa = _retained_case(e,t,r,**changed)
    assert m.observe(ee,tt,rr,aa) is m.Result.INVALID
    assert m.observe(ee,tt,None,None) is m.Result.INVALID


def test_unrecognized_tail_not_certified_but_mapped_magic_not_an_overlay(case,source,original):
    e,t,r,_ = case
    p = t.preliminary
    # Even a genuinely recorded linker output with an unmodeled tail is not certified.
    assert m.observe(*model(source,original,pre_edit=lambda x:x+b"opaque")) is m.Result.UNAVAILABLE
    assert m.observe(*_retained_case(e,t,r,pre=replace(p,raw=p.raw+b"opaque"))) is m.Result.INVALID
    marker = lambda x: x[:-16]+nw05_export.EMBED_MAGIC+x[-8:]
    assert m.observe(*model(source,original,pre_edit=marker)) is m.Result.ABSTRACT_PHASE_MODEL_ONLY


def test_delay_library_is_final_reference_not_stock_ordinary_dll_set(case,source,original):
    e,t,r,_ = case
    p, f = t.preliminary,t.final
    change = lambda raw: raw.replace(b"Delay.dll",b"Other.dll")
    assert nw05_export._pe_runtime_dependencies(change(p.raw)) == nw05_export._pe_runtime_dependencies(f.raw)
    assert m.imp.decode(change(f.raw)).delay != r.inventory.delay
    assert m.observe(*model(source,original,pre_edit=change)) is m.Result.ABSTRACT_PHASE_MODEL_ONLY
    assert m.observe(*model(source,original,final_edit=change)) is m.Result.INVALID


@pytest.mark.parametrize("phase", ["preliminary", "final"])
def test_checksum_disagreement_precedes_extent_and_missing_inputs(case, phase, monkeypatch):
    e,t,r,_ = case
    role = getattr(t, phase)
    delivered = nw05_export.embed_package(role.raw, t.delivery.nwp, t.delivery.manifest)
    # Substitute a boundary reading in the abstract model, not an edited PE section header.
    monkeypatch.setattr(m, "_physical_end", len)
    ee,tt,rr,aa = _retained_case(e,t,r,**{"pre" if phase == "preliminary" else "final":
                        replace(role,raw=delivered[:-1]+bytes([delivered[-1]^1]))})
    assert m.observe(ee,tt,rr,aa) is m.Result.INVALID
    assert m.observe(ee,tt,None,None) is m.Result.INVALID
    assert m.observe(*case) is m.Result.ABSTRACT_PHASE_MODEL_ONLY


def test_footer_shape_uses_two_body_anchors_not_just_a_mapped_string(case):
    _,t,_,_ = case
    package, manifest = t.delivery.nwp,t.delivery.manifest
    # Pure data layout, no PE: section positions and EOF are not inputs here.
    framed = nw05_export.embed_package(b"",package,manifest)
    assert m._delivery_framing(framed+b"padding",package,manifest)
    assert m._delivery_framing(framed[:-5],package,manifest)
    assert m._delivery_framing(package+manifest,package,manifest)
    assert m._delivery_framing(package+manifest+nw05_export.EMBED_MAGIC[:3],package,manifest)
    assert m._delivery_framing(framed[:-32],package,manifest)
    assert not m._delivery_framing(nw05_export.EMBED_MAGIC+b"ordinary mapped bytes"*6,package,manifest)
    assert not m._delivery_framing(package,package,manifest)


def test_stock_specialized_manifest_has_exact_ordinary_names_and_source(case):
    _,t,r,_ = case
    d = json.loads(t.delivery.manifest)
    assert d["retained"]["dependencies"] == ["static"]  # no delay-only name, symbol or extension
    assert d["retained"]["dependencies"] == nw05_export._pe_runtime_dependencies(t.preliminary.raw)
    assert d["retained"]["dependencies"] == nw05_export._pe_runtime_dependencies(t.final.raw)
    assert d["dependencies_source"] == "specialized-pe-imports"
    assert r.inventory.delay and m.observe(*case) is m.Result.ABSTRACT_PHASE_MODEL_ONLY


@pytest.mark.parametrize("change", ["wrong-list", "wrong-origin", "duplicate-name", "missing-origin"])
def test_resealed_manifest_cannot_override_stock_observations(case, change):
    e,t,r,_ = case
    metadata = json.loads(t.delivery.manifest)
    if change == "wrong-list":
        metadata["retained"]["dependencies"] = ["delay"]
    elif change == "wrong-origin":
        metadata["dependencies_source"] = "package-phase-requirements"
    elif change == "duplicate-name":
        metadata["retained"]["dependencies"] *= 2
    else:
        del metadata["dependencies_source"]
    nw05_export._refresh_manifest_sha256(metadata)
    manifest = nw05_export.optimizer.manifest_bytes(metadata)
    ee,tt,rr,aa = _retained_case(e,t,r,manifest=manifest)
    assert nw05_export.extract_embedded_package(tt.delivery.pe) == (tt.delivery.nwp,manifest)
    assert rr.inventory == m.imp.decode(tt.final.raw)
    assert m.observe(ee,tt,rr,aa) is m.Result.INVALID
    assert m.observe(ee,tt,None,None) is m.Result.INVALID


def _slot(pair, index, value):
    out = list(pair)
    out[index] = value
    return tuple(out)


@pytest.mark.parametrize("index", [0,1])
@pytest.mark.parametrize("missing", ["observation", "anchor", "both"])
def test_missing_independent_raw_return_never_admits(case,index,missing):
    e,t,r,a = case
    e = replace(e, returns=_slot(e.returns,index,None) if missing != "anchor" else e.returns,
                return_ids=_slot(e.return_ids,index,None) if missing != "observation" else e.return_ids)
    assert m.observe(e,t,r,a) is m.Result.UNAVAILABLE


@pytest.mark.parametrize("field", ["origin", "revision", "run", "attempt", "phase", "sequence", "recorder", "packager-event",
    "tool", "argv", "recipe", "path", "length", "digest"])
def test_supplied_return_contradiction_precedes_missing_sibling(case,field):
    e,t,r,a = case
    x = e.returns[1]
    changes = {"origin":{"scope":replace(x.scope,origin=e.reference_origin)},
               "revision":{"scope":replace(x.scope,key=replace(x.scope.key,revision="1"*40))},
               "run":{"scope":replace(x.scope,key=replace(x.scope.key,run=x.scope.key.run+1))},
               "attempt":{"scope":replace(x.scope,key=replace(x.scope.key,attempt=x.scope.key.attempt+1))},
               "phase":{"phase":"preliminary"}, "sequence":{"sequence":1},
               "recorder":{"recorder":x.scope.origin}, "packager-event":{"event":"packaging-complete"},
               "tool":{"tool":m.digest(b"other tool")}, "argv":{"argv":(*x.argv,"other")},
               "recipe":{"recipe":e.preliminary_recipe}, "path":{"path":x.scope.output},
               "length":{"length":x.length-1}, "digest":{"sha256":m.digest(b"another full output")}}
    y = replace(x,**changes[field])
    # Even a matching expected stamp cannot license wrong public semantics.
    e = replace(e,returns=(None,y),return_ids=(None,m.stamp(y)))
    assert m.observe(e,t,None,None) is m.Result.INVALID


def test_equal_outputs_cannot_swap_phase_or_borrow_another_arm(source,original,allow_fixture):
    a = model(source,original,"a",equal=True)
    b = model(source,original,"b",equal=True)
    e,t,r,ar = a
    assert e.returns[0].sha256 == e.returns[1].sha256 and e.return_ids[0] != e.return_ids[1]
    assert m.observe(replace(e,returns=e.returns[::-1]),t,r,ar) is m.Result.INVALID
    assert m.observe(replace(e,returns=(None,None),return_ids=e.return_ids[:1]*2),t,r,ar) is m.Result.INVALID
    assert m.observe(replace(e,recorder_origin=t.final.scope.origin),t,r,ar) is m.Result.INVALID
    assert m.observe(replace(e,returns=b[0].returns,return_ids=b[0].return_ids),t,r,ar) is m.Result.INVALID
    missing = (replace(e,returns=(None,None)),t,r,ar)
    be,bt,br,ba = b
    invalid = (replace(be,returns=(be.returns[1],None)),bt,br,ba)
    assert m.observe_pair(missing,invalid) is m.Result.INVALID
    assert m.observe_pair(missing,b) is m.Result.UNAVAILABLE


def test_new_archive_and_submitter_digest_do_not_mint_return_authority(case):
    e,t,r,_ = case
    p = t.preliminary
    other = replace(p,raw=p.raw[:-1]+bytes([p.raw[-1]^2]))
    ee,tt,rr,aa = _retained_case(e,t,r,pre=other)
    assert m.observe(ee,tt,rr,aa) is m.Result.INVALID
    supplied = replace(e.returns[0],sha256=m.digest(other.raw))
    assert m.observe(replace(ee,returns=(supplied,e.returns[1])),tt,rr,aa) is m.Result.INVALID
    assert m.observe(replace(ee,returns=(None,e.returns[1])),tt,rr,aa) is m.Result.UNAVAILABLE


@pytest.mark.parametrize("phase", ["preliminary","final"])
@pytest.mark.parametrize("case_type", ["whitespace", "damaged-marker", "both"])
def test_non_executable_envelope_veto_without_custody(case,monkeypatch,phase,case_type):
    e,t,r,a = case
    d=t.delivery
    # Abstract data-only stock package/manifest/footer, no executable prefix, no PE edits.
    manifest = d.manifest if case_type == "damaged-marker" else b" \t\r\n"+d.manifest+b"\n "
    packet = bytearray(nw05_export.embed_package(b"",d.nwp,manifest))
    if case_type == "whitespace":
        packet[-1] ^= 1
    else:
        packet[-nw05_export.EMBED_FOOTER_SIZE] ^= 1
    with pytest.raises(nw05_export.ExportError):
        nw05_export.extract_embedded_package(bytes(packet))
    # Exercise role selection and verdict ordering through separate safe input seams.
    original_check = m._delivery_framing
    assert original_check(bytes(packet),d.nwp,d.manifest) is True
    target = getattr(t,phase).raw
    monkeypatch.setattr(m,"_delivery_framing",lambda image,p,j:
                        original_check(bytes(packet) if image == target else image,p,j))
    assert m.observe(replace(e,returns=(None,None)),t,None,None) is m.Result.INVALID


def test_ambiguous_neutral_body_unavailable_even_with_custody(case,monkeypatch):
    e,t,r,a=case
    d=t.delivery
    decoder=m._delivery_framing
    opaque=d.nwp+b'{"duplicate":1,"duplicate":1}'+bytes(nw05_export.EMBED_FOOTER_SIZE)
    assert decoder(opaque,d.nwp,d.manifest) is None
    monkeypatch.setattr(m,"_delivery_framing",lambda image,p,j: decoder(opaque,p,j))
    assert m.observe(e,t,r,a) is m.Result.UNAVAILABLE

@pytest.mark.parametrize("role", ["submitter","packager"])
@pytest.mark.parametrize("variant", ["record-disagrees","enrollment-disagrees","recorder-alias"])
def test_enrolled_principal_bound_to_frozen_record_even_without_return(case,role,variant):
    e,t,r,a = case
    e = replace(e,returns=(None,None))
    new_id = e.recorder_origin if variant=="recorder-alias" else m.digest(b"another fixture principal")
    if variant != "record-disagrees":
        e = replace(e,**{role+"_id":new_id})
    if variant != "enrollment-disagrees":
        t = (replace(t,submitter_id=new_id) if role=="submitter"
             else replace(t,delivery=replace(t.delivery,packager_id=new_id)))
    assert m.observe(e,t,None,None) is m.Result.INVALID


def test_principals_in_same_namespace_do_not_identify_a_build(case):
    e,t,r,a=case
    assert {e.submitter_id,e.packager_id,e.recorder_origin}.isdisjoint({t.final.scope.origin,e.reference_origin})
    assert t.submitter_id==e.submitter_id and t.delivery.packager_id==e.packager_id
    assert m.observe(e,t,r,a) is m.Result.ABSTRACT_PHASE_MODEL_ONLY
    assert m.observe(replace(e,returns=(None,None)),t,r,a) is m.Result.UNAVAILABLE


@pytest.mark.parametrize("other_role", ["submitter","packager"])
def test_recorder_not_other_arms_enrolled_actor(case,other_role,source,original):
    b = model(source,original,"b")
    be,bt,br,ba=b
    principal=case[0].recorder_origin
    be=replace(be,**{other_role+"_id":principal},returns=(None,None))
    bt=(replace(bt,submitter_id=principal) if other_role=="submitter" else
        replace(bt,delivery=replace(bt.delivery,packager_id=principal)))
    assert m.observe(be,bt,None,None) is m.Result.UNAVAILABLE
    assert m.observe_pair(case,(be,bt,None,None)) is m.Result.INVALID


@pytest.mark.parametrize("a_phase,b_phase", [(0,0),(0,1),(1,0),(1,1)])
@pytest.mark.parametrize("donor_evidence", ["anchor-only","body-only","both"])
def test_missing_body_does_not_hide_trusted_cross_arm_commitment(case,source,original,
                                                                 a_phase,b_phase,donor_evidence):
    ae,at,_,_=case
    be,bt,_,_=model(source,original,"b")
    donor = ae.return_ids[a_phase]
    assert donor != be.return_ids[b_phase]
    if donor_evidence == "anchor-only":
        ae=replace(ae,returns=_slot(ae.returns,a_phase,None))
    elif donor_evidence == "body-only":
        ae=replace(ae,return_ids=_slot(ae.return_ids,a_phase,None))
    be=replace(be,returns=_slot(be.returns,b_phase,None),return_ids=_slot(be.return_ids,b_phase,donor))
    assert m.observe_pair((ae,at,None,None),(be,bt,None,None)) is m.Result.INVALID


@pytest.mark.parametrize("phase", [0,1])
def test_sibling_body_exposes_cross_phase_pin_even_with_other_anchor_missing(case,phase):
    e,t,r,a=case
    other=1-phase
    rows=_slot(e.returns,phase,None)
    ids=_slot(_slot(e.return_ids,phase,e.return_ids[other]),other,None)
    assert m.observe(replace(e,returns=rows,return_ids=ids),t,None,None) is m.Result.INVALID
    assert m.observe(replace(e,returns=rows),t,r,a) is m.Result.UNAVAILABLE

@pytest.mark.parametrize("kind", ["archive_id","reference_id"])
def test_known_nonreturn_commitment_cannot_fill_absent_return(case,kind):
    e,t,r,a=case
    ee=replace(e,returns=(None,None),return_ids=(None,getattr(e,kind)))
    assert m.observe(ee,t,None,None) is m.Result.INVALID


def test_recorder_is_independent_even_when_submitter_also_packages(case):
    e,t,r,a=case
    principal=e.submitter_id
    valid=_retained_case(replace(e,packager_id=principal),
                         replace(t,delivery=replace(t.delivery,packager_id=principal)),r)
    assert m.observe(*valid) is m.Result.ABSTRACT_PHASE_MODEL_ONLY


_ALL_SLOT_PAIRS = [(0,1), (0,2), (0,3), (1,2), (1,3), (2,3)]


@pytest.mark.parametrize("left,right", _ALL_SLOT_PAIRS)
@pytest.mark.parametrize("swapped", [False, True])
def test_distinct_return_pins_without_either_body(case,source,original,left,right,swapped):
    # Slot order: A/pre, A/final, B/pre, B/final. Never supply the missing
    # bodies through a side channel; the traces are identical in both controls.
    arms=[case,model(source,original,"b")]
    ids=[v for e,*_ in arms for v in e.return_ids]
    assert len(set(ids)) == 4
    if swapped:
        ids[left],ids[right] = ids[right],ids[left]
    for arm,(e,t,r,a) in enumerate(arms):
        records=tuple(None if 2*arm+i in (left,right) else v for i,v in enumerate(e.returns))
        arms[arm]=(replace(e,returns=records,return_ids=tuple(ids[2*arm:2*arm+2])),t,r,a)
    expected = m.Result.INVALID if swapped else m.Result.UNAVAILABLE
    assert m.observe_pair(*arms) is expected
    # An unrelated missing reference/archive does not hide a proven contradiction.
    assert m.observe_pair(*(row[:2]+(None,None) for row in arms)) is expected
    if left//2 == right//2:
        assert m.observe(*arms[left//2]) is expected


def test_unknown_pin_and_missing_body_are_not_a_foreign_slot(case):
    e,t,r,a = case
    unknown = m.digest(b"opaque model anchor, no identified return")
    ee = replace(e,return_ids=(unknown,e.return_ids[1]),returns=(None,e.returns[1]))
    assert m.observe(ee,t,r,a) is m.Result.UNAVAILABLE
    assert m.observe(replace(ee,returns=e.returns),t,r,a) is m.Result.INVALID


@pytest.mark.parametrize("role", ["untyped-link", "wrong-link-scope", "untyped-argv", "archive-disagrees"])
def test_missing_returns_do_not_excuse_invalid_projection_inputs(case,role):
    from types import SimpleNamespace
    e,t,r,a = case
    ee = replace(e,returns=(None,None))
    if role == "untyped-link":
        t = replace(t,preliminary=SimpleNamespace(**vars(t.preliminary)))
        a = None
    elif role == "wrong-link-scope":
        t = replace(t,preliminary=replace(t.preliminary,scope=replace(t.preliminary.scope,build="other")))
        a = None
    elif role == "untyped-argv":
        ee = replace(ee,argv=list(ee.argv))
    else:
        a = replace(a,trace_digest=m.digest(b"other retained trace"))
    assert m.observe(ee,t,r,a) is m.Result.INVALID


def test_return_projections_never_supply_missing_positive_receipts(case,source,original):
    other=model(source,original,"b")
    for e,t,r,a in (case,other):
        assert m.observe(e,t,r,a) is m.Result.ABSTRACT_PHASE_MODEL_ONLY
        assert m.observe(replace(e,returns=(None,None)),t,r,a) is m.Result.UNAVAILABLE
        assert m.observe(e,t,r,None) is m.Result.UNAVAILABLE
        assert m.observe(e,t,None,a) is m.Result.UNAVAILABLE


@pytest.mark.parametrize("donor,recipient", [(i,j) for i in range(4) for j in range(4) if i!=j])
def test_foreign_slot_pin_can_be_identified_without_donor_pin_or_body(case,source,original,donor,recipient):
    arms=[case,model(source,original,"b")]
    ids=[v for e,*_ in arms for v in e.return_ids]
    ids[recipient],ids[donor]=ids[donor],None
    for arm,(e,t,r,a) in enumerate(arms):
        records=tuple(None if 2*arm+i in (donor,recipient) else v for i,v in enumerate(e.returns))
        arms[arm]=(replace(e,returns=records,return_ids=tuple(ids[2*arm:2*arm+2])),t,r,a)
    assert m.observe_pair(*arms) is m.Result.INVALID
