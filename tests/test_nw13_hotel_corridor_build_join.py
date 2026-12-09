"""Causal controls for the synthetic-only E3.2c join."""
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import re
import struct
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import nw05_export
import nwp_package
from nw13 import hotel_corridor_arm_verify as pe
from nw13 import hotel_corridor_build_join as j
from nw13 import hotel_corridor_custody as e2
from nw13 import hotel_corridor_direct_imports as d
from nw13 import hotel_corridor_transfer as e1
import test_nw13_hotel_corridor_arm_verify as arm_fixture
import test_nw13_hotel_corridor_direct_imports as import_fixture
import test_nw13_hotel_corridor_prelink_header as prelink_fixture
from test_nw13_hotel_corridor_arm_verify import source
from test_nw13_hotel_corridor_prelink_header import allow_fixture, original

DXIL = arm_fixture.DXIL
SHA = lambda b: sha256(b).hexdigest()
RECIPE = SHA(b"original final role recipe")
TOOL = SHA(b"pinned fixture tool")


def _seal(handle, producer, record):
    canonical = j.canonical_receipt(handle, producer, record)
    return j.Anchor(handle, producer, SHA(canonical)), j.Receipt(handle, producer, record, canonical)


def _data(source, original, *, slot="a", mode="ordinary", manifest_dxil_size=None):
    bounds = b"".join(struct.pack("<6f", *(float(f[:-1]) for f in row.split(",")))
                      for row in re.findall(r"^\{([^}]+)\},?$", original.header.decode(), re.MULTILINE))
    assert len(bounds) == 408 and SHA(bounds) == prelink_fixture.pre._BOUNDS
    image = import_fixture.fixture()
    if mode == "unsupported":
        import_fixture.put(image, import_fixture.raw(0x1000), "I", 0)
    elif mode == "malformed":
        import_fixture.put(image, import_fixture.raw(0x1000)+12, "I", 0x200)
    dx, bb = import_fixture.raw(0x1260), import_fixture.raw(0x1400)
    image[dx:dx+len(DXIL)] = DXIL
    image[bb:bb+len(bounds)] = bounds
    header_sha = SHA(original.header)
    old_pins, arm = arm_fixture.fixture(source, template=bytes(image), mutate=lambda m:
        m["film_lowering"].update(payload_sha256="sha256:" + header_sha,
                                  inline_shader_bytes=(len(DXIL) if manifest_dxil_size is None else manifest_dxil_size)))
    key = replace(arm.key, slot="original/dxr-"+slot, artifact_id=(3 if slot == "a" else 4))
    origin, ref_origin = SHA(("build-"+slot).encode()), SHA(("reference-"+slot).encode())
    pins = replace(old_pins, key=key, build_origin_sha256=origin)
    # This expected inventory is a literal independent reference fixture,
    # never obtained by decoding this candidate's (possibly mutated) PE.
    ref, ref_row = _seal("reference-"+slot, "reference-link", j.Reference(
        key, ref_origin, TOOL, RECIPE, import_fixture.INVENTORY))
    comp_record = j.Compile(key, origin, TOOL, RECIPE, prelink_fixture.sources(), original.header,
                            DXIL, ("object-"+slot).encode())
    comp, comp_row = _seal("compile-"+slot, "compiler-read", comp_record)
    obj = SHA(comp_record.object_bytes)
    final, final_row = _seal("final-"+slot, "final-link", j.FinalLink(
        key, origin, TOOL, RECIPE, comp.sha256, obj, (SHA(b"other object"), obj),
        pins.pe_sha256, j.Extent(bb, 0x1400, len(bounds), SHA(bounds), obj),
        j.Extent(dx, 0x1260, len(DXIL), SHA(DXIL), obj)))
    delivery, delivery_row = _seal("delivery-"+slot, "artifact-store", j.Delivery(
        key, origin, final.sha256, arm.pe, arm.nwp, arm.manifest))
    e = j.Enrollment(pins, TOOL, RECIPE, header_sha, ref_origin, ref, comp, final, delivery)
    return key, j.FixtureVerifier((e,), (ref_row,), (comp_row,), (final_row,), (delivery_row,))


@pytest.fixture
def good(source, original, allow_fixture):
    return _data(source, original)


def _replace_record(v, depot, edit, *, reseal=False):
    row, = getattr(v, depot)
    record = edit(row.record)
    if not reseal:
        return replace(v, **{depot: (replace(row, record=record),)})
    a, r = _seal(row.handle, row.producer, record)
    attr = {"references":"reference", "compiles":"compile", "final_links":"final_link",
            "deliveries":"delivery"}[depot]
    return replace(v, enrollments=(replace(v.enrollments[0], **{attr:a}),), **{depot:(r,)})


def test_one_exact_synthetic_join_replays_all_three(good):
    key, v = good
    outcome = v.observe(key)
    assert outcome == j.SyntheticJoin(j.Status.SYNTHETIC_BUILD_JOIN_ONLY, (
        "pinned_dxil_present_only", "source_prelink_header_match_only", "direct_import_declarations_match_only"))
    with pytest.raises(TypeError):
        bool(outcome)
    assert not isinstance(outcome, (e1.Build, e1.Launch, e1.Result, pe.StaticDxilObservation))
    assert e1.admit(outcome, None, None, None).status is e1.Status.INVALID_FIRST
    assert e2.admit_from_custody(outcome, None).status is e1.Status.INVALID_FIRST


@pytest.mark.parametrize("depot", ["references", "compiles", "final_links", "deliveries"])
def test_missing_authority_and_forged_output_stay_nonadmitting(good, depot):
    key, v = good
    assert replace(v, **{depot: ()}).observe(key).status is j.Status.UNAVAILABLE
    assert replace(v, **{depot: (j.SyntheticJoin(j.Status.SYNTHETIC_BUILD_JOIN_ONLY),)}).observe(key).status is j.Status.INVALID


@pytest.mark.parametrize("depot", ["references", "compiles", "final_links", "deliveries"])
def test_equal_bytes_role_swap_and_reattached_key(source, original, allow_fixture, depot):
    a, va = _data(source, original)
    b, vb = _data(source, original, slot="b")
    assert a != b and va.deliveries[0].record.pe == vb.deliveries[0].record.pe
    assert va.compiles[0].record.header_read == vb.compiles[0].record.header_read
    assert va.references[0].record.intended == vb.references[0].record.intended
    arow, = getattr(va, depot)
    brow, = getattr(vb, depot)
    assert replace(vb, **{depot: (brow, arow)}).observe(b).status is j.Status.SYNTHETIC_BUILD_JOIN_ONLY
    borrowed = replace(arow, handle=brow.handle)
    assert replace(vb, **{depot: (borrowed,)}).observe(b).status is j.Status.INVALID
    _, rebound = _seal(brow.handle, brow.producer, replace(borrowed.record, key=b))
    assert replace(vb, **{depot: (rebound,)}).observe(b).status is j.Status.INVALID


def test_resealed_borrowed_run_and_self_derived_reference(good):
    key, v = good
    a, = v.references
    invented = d.decode(v.deliveries[0].record.pe[:0xc00])
    assert invented == a.record.intended  # equal values, wrong authority
    bad, row = _seal(a.handle, "different-producer-label", replace(a.record, intended=invented))
    assert bad.sha256 != v.enrollments[0].reference.sha256
    assert replace(v, references=(row,)).observe(key).status is j.Status.INVALID
    malicious_envelope = replace(a, canonical=b"a" * 64)
    assert replace(v, references=(malicious_envelope,)).observe(key).status is j.Status.INVALID
    bad = _replace_record(v, "references", lambda r: replace(r, key=replace(key, run=key.run+1)), reseal=True)
    assert bad.observe(key).status is j.Status.INVALID


@pytest.mark.parametrize("change", [
    lambda r: replace(r, compile_receipt_sha256=SHA(b"preliminary-only")),
    lambda r: replace(r, selected_objects=(SHA(b"unselected prelink candidate"),)),
    lambda r: replace(r, selected_objects=(r.input_object_sha256,)*2),
    lambda r: replace(r, input_object_sha256=r.selected_objects[0]),
    lambda r: replace(r, bounds=replace(r.bounds, sha256=SHA(b"wrong rows"))),
    lambda r: replace(r, bounds=replace(r.bounds, member_sha256=r.selected_objects[0])),
    lambda r: replace(r, bounds=replace(r.bounds, offset=r.bounds.offset+4, rva=r.bounds.rva+4)),
    lambda r: replace(r, dxil=replace(r.dxil, rva=r.dxil.rva+16)),
])
def test_final_membership_and_selected_extents_even_under_valid_fixture_receipt(good, change):
    key, v = good
    mutated = _replace_record(v, "final_links", change, reseal=True)
    # Supply a delivery independently bound to this newly enrolled final
    # receipt, so the claimed failure has to be in the final-link evidence.
    final_sha = mutated.enrollments[0].final_link.sha256
    mutated = _replace_record(mutated, "deliveries", lambda x: replace(
        x, final_link_receipt_sha256=final_sha), reseal=True)
    assert mutated.observe(key).status is j.Status.INVALID


def test_actual_compiler_read_and_role_provenance(good):
    key, v = good
    # The fixture final link can reuse the exact earlier object. A bad
    # observed header remains a contradiction despite missing final evidence.
    wrong = _replace_record(v, "compiles", lambda r: replace(r, header_read=r.header_read+b" "), reseal=True)
    assert replace(wrong, final_links=(), deliveries=()).observe(key).status is j.Status.INVALID
    inspection = _replace_record(v, "compiles", lambda r: replace(r, sources=prelink_fixture.sources(True)), reseal=True)
    assert replace(inspection, final_links=(), deliveries=()).observe(key).status is j.Status.INVALID
    assert replace(v, final_links=(), deliveries=()).observe(key).status is j.Status.UNAVAILABLE


def test_final_delivery_cannot_borrow_valid_other_package_or_preliminary(good):
    key, v = good
    for change in (
        lambda r: replace(r, nwp=r.manifest),
        lambda r: replace(r, final_link_receipt_sha256=SHA(b"preliminary final label")),
        lambda r: replace(r, key=replace(key, attempt=key.attempt+1)),
    ):
        bad = _replace_record(v, "deliveries", change, reseal=True)
        assert bad.observe(key).status is j.Status.INVALID


def test_unsupported_precedes_missing_but_not_known_contradiction(source, original, allow_fixture):
    key, v = _data(source, original, mode="unsupported")
    assert v.observe(key).status is j.Status.UNSUPPORTED
    assert replace(v, references=()).observe(key).status is j.Status.UNSUPPORTED
    wrong = _replace_record(v, "compiles", lambda r: replace(r, sources=prelink_fixture.sources(True)), reseal=True)
    assert replace(wrong, references=(), final_links=()).observe(key).status is j.Status.INVALID
    key, malformed = _data(source, original, mode="malformed")
    assert replace(malformed, compiles=(), references=()).observe(key).status is j.Status.INVALID

def test_independently_valid_companion_manifest_does_not_match_another_pe(good):
    key, v = good
    delivery = v.deliveries[0].record
    pe_only = delivery.pe[:-(len(delivery.nwp)+len(delivery.manifest)+nw05_export.EMBED_FOOTER_SIZE)]
    alternate = json.loads(delivery.manifest)
    alternate["fixture_label"] = "independently valid alternative exterior"
    exterior = nwp_package.canonical_json_bytes(alternate)
    other_pe = nw05_export.embed_package(pe_only, delivery.nwp, exterior)
    pins = v.enrollments[0].pins
    alternate_pins = replace(pins, pe_sha256=SHA(other_pe), manifest_sha256=SHA(exterior))
    alternate_arm = pe.Arm(key, delivery.origin, other_pe, delivery.nwp, exterior)
    assert pe.observe(alternate_pins, alternate_arm, DXIL).status is pe.Status.PINNED_DXIL_PRESENT_ONLY
    # Both component artifacts have immutably enrolled hashes, but not a
    # common PE/footer. The internal static verifier must reject the pairing.
    mixed = replace(v, enrollments=(replace(v.enrollments[0], pins=replace(
        pins, manifest_sha256=SHA(exterior))),))
    mixed = _replace_record(mixed, "deliveries", lambda r: replace(r, manifest=exterior), reseal=True)
    assert mixed.observe(key).status is j.Status.INVALID


def test_independently_valid_reference_declarations_are_ordered_and_typed(good):
    key, v = good
    variants = [
        lambda i: replace(i, delay=()),
        lambda i: replace(i, delay=None),
        lambda i: replace(i, delay=(replace(i.delay[0], symbols=("MappedName", 102)),)),
        lambda i: replace(i, normal=(replace(i.normal[0], symbols=(101, "MappedName", "MappedName")),)),
    ]
    for change in variants:
        other = _replace_record(v, "references", lambda r: replace(r, intended=change(r.intended)), reseal=True)
        assert other.observe(key).status is j.Status.INVALID


@pytest.mark.parametrize(("mode", "incomplete"), [
    ("ordinary", j.Status.UNAVAILABLE),
    ("unsupported", j.Status.UNSUPPORTED),
])
@pytest.mark.parametrize("delta", [0, 1, -1])
def test_present_final_dxil_size_disagrees_with_authenticated_manifest_before_missing_compile(
        source, original, allow_fixture, mode, incomplete, delta):
    key, v = _data(source, original, mode=mode, manifest_dxil_size=len(DXIL)+delta)
    # Both altered manifest bytes and the real selected extent have their own
    # trusted fixture seals. Take away the compile receipt, not its pin: the
    # two remaining authenticated records can still contradict each other.
    v = replace(v, compiles=())
    assert v.observe(key).status is (j.Status.INVALID if delta else incomplete)
    # Without the selected-extent observation this particular contradiction
    # is not independently known. Matching or missing evidence never admits.
    assert replace(v, final_links=()).observe(key).status is incomplete
