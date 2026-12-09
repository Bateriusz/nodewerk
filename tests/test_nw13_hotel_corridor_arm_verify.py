"""E3.1 static-only controls. No native program, adapter, or Windows runner."""
from __future__ import annotations

import hashlib
from dataclasses import replace
from pathlib import Path
import struct
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import nw04_fixture
import nw05_export
import nw13_evidence as evidence
import nw05_optimizer
import nw13_film
import nw13_production
import nwp_package as nwp
import offline_shader_pack
from nw13 import hotel_corridor_arm_verify as v
from nw13 import hotel_corridor_custody as e2
from nw13 import hotel_corridor_transfer as e1


def sha(b):
    return hashlib.sha256(b).hexdigest()


DXIL = nw04_fixture.make_dxil_container(minor=5)
U32 = lambda b, o, x: struct.pack_into("<I", b, o, x)
OPT = 0x98
TABLE = OPT + 240
RAW = 0x200
RVA = 0x1000
FLAGS = 0x40000040
KEY = v.Key("a" * 40, e1.SOURCE_BLOBS, "original/dxr-a", 3, 5, 1)


def image(sections=None, overlay=b""):
    """Build two possible mapped pages in a PE32+ parser fixture, not a player."""
    if sections is None:
        sections = [(512, RVA, 512, RAW, FLAGS, DXIL)]
    b = bytearray(max(512, *(off + size for _, _, size, off, _, _ in sections)))
    b[:2] = b"MZ"
    U32(b, 0x3c, 0x80)
    b[0x80:0x84] = b"PE\0\0"
    struct.pack_into("<HHIIIHH", b, 0x84, 0x8664, len(sections), 0, 0, 0, 240, 2)
    struct.pack_into("<H", b, OPT, 0x20b)
    struct.pack_into("<II", b, OPT+32, 4096, 512)
    struct.pack_into("<II", b, OPT+56, 12288, 512)
    U32(b, OPT+108, 16)
    for i, (vs, va, rs, off, flags, data) in enumerate(sections):
        sec = TABLE + 40*i
        b[sec:sec+6] = b".rdata"
        struct.pack_into("<IIII", b, sec+8, vs, va, rs, off)
        U32(b, sec+36, flags)
        assert len(data) <= rs
        b[off:off+len(data)] = data
    return bytes(b) + overlay


@pytest.fixture(scope="module")
def source(tmp_path_factory):
    d = nw13_production.load_production(ROOT, "fixtures/nw13/hotel_corridor.production.json")
    g, _ = nw13_production.film_graph(ROOT, d)
    workload = nw13_film.admit_film(g, g.nodes["film"])[-1]
    song = nw13_production.playback_song(ROOT, d, graph=g)
    assert sha(song) == v._SONG
    assert sha(nwp.canonical_json_bytes(workload)) == v._WORKLOAD
    assert nw05_optimizer.optimize_graph(g).ir_sha256() == v._GRAPH_IR
    # Compile the actual editable graph and song with the repository's test DXC.
    # This is real frame/History/NWAS structure, not a signed Windows build.
    dest = tmp_path_factory.mktemp("nw138-e3-graph")
    with pytest.MonkeyPatch.context() as monkey:
        monkey.setenv("NODEWERK_NW03_TEST_DIGEST", "1")
        artifact = nw05_export.export_graph(ROOT / d["graph"], dest, allow_test_payloads=True,
                         audio_song_payload=song).artifacts[nwp.COMMON_PROFILE_ID]
    return artifact.package_bytes, workload, song, artifact.manifest


@pytest.fixture
def synthetic_shader(monkeypatch):
    # The shipped verifier always requests the stock non-test parser. Enable only
    # this known test blob at that seam; leave the production denial independently tested.
    real = offline_shader_pack.validate_dxil_container
    def validate(blob, **kw):
        if kw.get("qualified_shader_model") is not None and blob == DXIL:
            assert kw == {"allow_test_container": False, "qualified_shader_model": "cs_6_5"}
            kw["allow_test_container"] = True
        return real(blob, **kw)
    monkeypatch.setattr(offline_shader_pack, "validate_dxil_container", validate)


def fixture(source, *, template=None, nwp_override=None, mutate=None):
    original, workload, song, base_manifest = source
    package = nwp_override if nwp_override is not None else original
    lower = {"feature": "dxr_inline_ray_query", "profile_id": evidence.RAY_PROFILE_ID,
             "requirements_digest": evidence.RAY_REQUIREMENTS_DIGEST, "lowering": "dxr.inline_ray_query.cs6_5",
             "shader_model": "6_5", "fallback_artifact_id": evidence.RAY_FALLBACK_ID,
             "capability_provenance": "compile_target_only_not_observed", "command_abi_profile": nwp.COMMON_PROFILE_ID,
             "revision": KEY.revision, "inline_shader_sha256": "sha256:"+sha(DXIL), "inline_shader_bytes":len(DXIL),
             "target_contract":"nw13.inline-ray-target.v1",
             "minimum_requirements":{"feature_level":"12_0","shader_model":"6_5","raytracing_tier":"1_1"},
             "budgets":{"max_ray_length":64,"max_samples":1,"max_bounces":1,"max_as_bytes":16777216,"max_as_boxes":32},
             "runtime_dependencies":["d3d12","dxgi"],"payload_sha256":"sha256:"+"b"*64,"bounds_count":17,
             "film_workload":workload,"acceleration_builds":{"bottom":1,"top":1,"per_frame":0}}
    m = {**base_manifest, "optional_artifact":True,"artifact_profile_id":nwp.COMMON_PROFILE_ID,
         "artifact_requirements_digest":nwp.COMMON_REQUIREMENTS_DIGEST, "package_sha256":sha(package),
         "present_geometry":{"width":48,"height":27},"audio":{"song_sha256":sha(song)},"film_lowering":lower}
    if mutate:
        mutate(m)
    manifest = nwp.canonical_json_bytes(m)
    pe = nw05_export.embed_package(image() if template is None else template, package, manifest)
    return (v.Pins(KEY, sha(b"independent-fixture-origin"), sha(pe), sha(package), sha(manifest), sha(song),
                   sha(DXIL), sha(nwp.canonical_json_bytes(lower))), v.Arm(KEY, sha(b"independent-fixture-origin"), pe, package, manifest))


def test_present(source, synthetic_shader):
    pins, arm = fixture(source)
    got = v.observe(pins, arm, DXIL)
    assert got == v.StaticDxilObservation(v.Status.PINNED_DXIL_PRESENT_ONLY, sha(arm.pe), sha(DXIL), RVA)
    assert v.observe(replace(pins,key=replace(KEY,slot="original/dxr-b")),
                     replace(arm,key=replace(KEY,slot="original/dxr-b")),DXIL).status == got.status


def test_retail_path_rejects_test_container(source):
    assert v.observe(*fixture(source), DXIL).status is v.Status.INVALID


def test_authentication_and_absence(source, synthetic_shader):
    pins, arm = fixture(source)
    for p, a, d in ((None,arm,DXIL),(pins,None,DXIL),(pins,arm,None)):
        assert v.observe(p,a,d).status is v.Status.UNAVAILABLE
    for p, a, d in ((replace(pins,pe_sha256="b"*64),arm,DXIL),
                    (replace(pins,nwp_sha256="b"*64),arm,DXIL),
                    (replace(pins,manifest_sha256="b"*64),arm,DXIL),
                    (replace(pins,dxil_sha256="b"*64),arm,DXIL),
                    (replace(pins,build_origin_sha256=""),None,None),
                    (pins,replace(arm,build_origin_sha256="a"*64),DXIL),
                    (replace(pins,key=replace(KEY,attempt=True)),None,None),
                    (replace(pins,lowering_sha256="b"*64),arm,DXIL),
                    (pins,replace(arm,key=replace(KEY,run=18)),DXIL),
                    (pins,replace(arm,key=replace(KEY,slot="original/common")),DXIL),
                    (pins,replace(arm,key=replace(KEY,source_blobs=("a"*40,)*5)),DXIL),
                    (pins,arm,nw04_fixture.make_dxil_container()), (None,None,b"not DXIL")):
        assert v.observe(p,a,d).status is v.Status.INVALID


@pytest.mark.parametrize("mutate", [
    lambda m: m.update(optional_artifact=False),
    lambda m: m.update(ir_sha256="sha256:v1:"+"a"*64),
    lambda m: m.update(present_geometry={"width":1920,"height":1080}),
    lambda m: m["audio"].update(song_sha256="b"*64),
    lambda m: m["film_lowering"].update(capabilities={"adapter_selected":True}),
    lambda m: m["film_lowering"].update(inline_shader_sha256="sha256:"+"b"*64),
    lambda m: m["film_lowering"].update(film_workload={"raster":[1920,1080]}),
    lambda m: m["film_lowering"]["budgets"].update(max_bounces=True),
    lambda m: m["film_lowering"].update(revision="1"*40),
    lambda m: m["film_lowering"].update(shader_model="6_0")])
def test_resealed_wrong_role_or_metadata(source, synthetic_shader, mutate):
    assert v.observe(*fixture(source,mutate=mutate), DXIL).status is v.Status.INVALID


def test_substituted_companions(source, synthetic_shader):
    pins, arm = fixture(source)
    for p, a in ((replace(pins,manifest_sha256=sha(arm.manifest+b" ")),replace(arm,manifest=arm.manifest+b" ")),
                 (replace(pins,nwp_sha256=sha(arm.nwp+b"x")),replace(arm,nwp=arm.nwp+b"x"))):
        assert v.observe(p,a,DXIL).status is v.Status.INVALID


def test_decoded_package_extent(source, synthetic_shader):
    other = nw04_fixture.build_compute_display_package()
    other.audio_song = source[2]
    assert v.observe(*fixture(source,nwp_override=nwp.encode_package(other)),DXIL).status is v.Status.INVALID


@pytest.mark.parametrize("sections,overlay", [
    ([(len(DXIL)-1,RVA,512,RAW,FLAGS,DXIL)],b""),  # starts mapped, ends in raw alignment padding
    ([(512,RVA,512,RAW,FLAGS,DXIL+DXIL)],b""),
    ([(512,RVA,512,RAW,FLAGS,b"")],DXIL),
    ([(512,RVA,512,RAW,FLAGS,b"")],b""),
    ([(512,RVA,512,RAW,FLAGS|0x80000000,DXIL)],b""),
    ([(512,RVA,512,RAW,FLAGS|0x20000000,DXIL)],b""),
    ([(512,RVA,512,RAW,FLAGS,DXIL),(512,RVA,512,1024,FLAGS,b"")],b""),
    ([(512,RVA,512,RAW,FLAGS,DXIL),(512,8192,512,RAW,FLAGS,b"")],b""),
    ([(512,RVA,512,RAW,FLAGS,bytes(502)+DXIL[:10]),(512,8192,512,1024,FLAGS,DXIL[10:])],b""),
    ([(512,12288,512,RAW,FLAGS,DXIL)],b""),
])
def test_whole_mapped_container_only(source, synthetic_shader, sections, overlay):
    assert v.observe(*fixture(source,template=image(sections,overlay)),DXIL).status is v.Status.INVALID


@pytest.mark.parametrize("change", ["linked-aabb","normal-import","delay-import"])
def test_residuals_never_supply_admission(source, synthetic_shader, change):
    b = bytearray(image())
    if change == "linked-aabb":
        b[RAW+320:RAW+344] = struct.pack("<6f", -1, -1, -1, 2, 1, 1)
    else:
        directory = 1 if change == "normal-import" else 13
        struct.pack_into("<II", b, OPT+112+directory*8, RVA+320, 32)
        b[RAW+320:RAW+352] = bytes(range(32))
    pins, arm = fixture(source,template=bytes(b))
    obs = v.observe(pins,arm,DXIL)
    assert obs.status is v.Status.PINNED_DXIL_PRESENT_ONLY
    with pytest.raises(TypeError):
        bool(obs)
    assert e1.admit(obs,obs,None,None).status is e1.Status.INVALID_FIRST
    assert e2.admit_from_custody(obs,None).status is e1.Status.INVALID_FIRST

@pytest.mark.parametrize("with_pins,with_shader", [(False, False), (True, False), (False, True), (True, True)])
@pytest.mark.parametrize("fault", [
    "none", "root-array", "graph-ir", "extent", "song", "revision", "lowering-claim",
    "nwp-digest", "digest-shape", "length-shape", "overlarge-length",
    "ambiguous-map", "malformed-pe", "no-eligible-section",
])
def test_supplied_intrinsic_evidence_precedes_missing_authority(source, synthetic_shader, with_pins,
                                                               with_shader, fault):
    mutations = {
        "graph-ir": lambda m: m.update(ir_sha256="sha256:v1:"+"a"*64),
        "extent": lambda m: m.update(present_geometry={"width":1920, "height":1080}),
        "song": lambda m: m["audio"].update(song_sha256="b"*64),
        "revision": lambda m: m["film_lowering"].update(revision="1"*40),
        "lowering-claim": lambda m: m["film_lowering"].update(capabilities={"adapter_selected":True}),
        "nwp-digest": lambda m: m.update(package_sha256="0"*64),
        "digest-shape": lambda m: m["film_lowering"].update(inline_shader_sha256="sha256:oops"),
        "length-shape": lambda m: m["film_lowering"].update(inline_shader_bytes=True),
        "overlarge-length": lambda m: m["film_lowering"].update(inline_shader_bytes=16384),
    }
    template = None
    if fault == "ambiguous-map":
        template = image([(512,RVA,512,RAW,FLAGS,DXIL), (512,RVA,512,1024,FLAGS,b"")])
    elif fault == "malformed-pe":
        template = b"not a mapped PE"
    elif fault == "no-eligible-section":
        template = image([(512,RVA,512,RAW,FLAGS|0x80000000,DXIL)])
    pins, arm = fixture(source, template=template, mutate=mutations.get(fault))
    if fault == "root-array":
        # Reseal all 3 submitted bytes and their digests so no earlier checksum can mask the discriminator.
        pe = nw05_export.embed_package(image(), arm.nwp, b"[]")
        arm = replace(arm, pe=pe, manifest=b"[]")
        pins = replace(pins, pe_sha256=sha(pe), manifest_sha256=sha(b"[]"))
    result = v.observe(pins if with_pins else None, arm, DXIL if with_shader else None)
    if fault != "none":
        assert result.status is v.Status.INVALID
    elif with_pins and with_shader:
        assert result.status is v.Status.PINNED_DXIL_PRESENT_ONLY
    else:
        assert result.status is v.Status.UNAVAILABLE


def test_partial_authorities_are_independently_reconciled(source, synthetic_shader):
    pins, arm = fixture(source)
    # Independent compiler bytes are missing, but the pin/manifest conflict is decidable.
    assert v.observe(replace(pins, lowering_sha256="0"*64), arm, None).status is v.Status.INVALID
    assert v.observe(replace(pins, dxil_sha256="0"*64), arm, None).status is v.Status.INVALID
    # Pins are missing, but the independently supplied bytes can still disprove presence.
    _, wrong = fixture(source, template=image([(512,RVA,512,RAW,FLAGS,b"")]))
    assert v.observe(None, wrong, DXIL).status is v.Status.INVALID
    # With neither independent input, a plausible empty candidate region cannot prove absence
    # of the specific expected shader; it cannot produce a positive observation either.
    assert v.observe(None, wrong, None).status is v.Status.UNAVAILABLE
