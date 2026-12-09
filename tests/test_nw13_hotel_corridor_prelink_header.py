"""E3.2a checks the real header factory's input to C++, not its linked output."""
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import struct
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import nw03_compiler as compiler
import nw04_fixture
import nw13_film
import offline_shader_pack
from nw13 import hotel_corridor_arm_verify as pe
from nw13 import hotel_corridor_prelink_header as pre
from nw13 import hotel_corridor_transfer as e1


DXIL = nw04_fixture.make_dxil_container(minor=5)
KEY = pe.Key("a"*40, e1.SOURCE_BLOBS, "original/dxr-a", 3, 5, 1)
ORIGIN = sha256(b"test compile lineage A").hexdigest()
PIN = pre.CompilePin(KEY, ORIGIN, sha256(DXIL).hexdigest())
FIXTURES = ROOT / "fixtures" / "nw13"


def sources(inspection=False):
    prefix = "hotel_corridor.inspection" if inspection else "hotel_corridor"
    return tuple((FIXTURES / path).read_bytes() for path in
                 (prefix + ".production.json", prefix + ".nwgraph", "geometry_room.json",
                  "hotel_corridor.scene.json", "hotel_corridor.song.json"))


@pytest.fixture(scope="module")
def original(tmp_path_factory):
    # We replace only the external DXC invocation, not the header factory.
    # This fixture is not a retail compile, Windows link, or import proof.
    def fake_compile(shader, path, *, qualified_shader_model, **kwargs):
        assert qualified_shader_model == "cs_6_5" and shader.hlsl.startswith("#define INLINE_RAY 1\n")
        path.write_bytes(DXIL)

    root = tmp_path_factory.mktemp("nw138-prelink")
    result = []
    with pytest.MonkeyPatch.context() as m:
        m.setattr(compiler, "compile_generated_shader", fake_compile)
        for tag in ("hotel_corridor", "hotel_corridor.inspection"):
            graph = compiler.load_graph(FIXTURES / (tag + ".nwgraph"))
            target = root / tag
            receipt = nw13_film.compile_inline_ray_payload(graph, target, Path("not-invoked-dxc"))
            header = (target / "nw13_inline_ray_payload.h").read_bytes()
            assert receipt["payload_sha256"] == "sha256:" + sha256(header).hexdigest()
            assert receipt["bounds_count"] == 17
            result.append(header)
    # Both profiles have the same box table. A synthetic identical shader also
    # yields identical headers; independent source and role pins must decide.
    assert result[0] == result[1]
    return pre.SubmittedHeader(KEY, ORIGIN, result[0])


@pytest.fixture
def allow_fixture(monkeypatch):
    strict = offline_shader_pack.validate_dxil_container

    def validate(blob, *, allow_test_container, qualified_shader_model):
        assert not allow_test_container and qualified_shader_model == "cs_6_5"
        return strict(blob, allow_test_container=(blob == DXIL), qualified_shader_model=qualified_shader_model)

    monkeypatch.setattr(offline_shader_pack, "validate_dxil_container", validate)


def test_stock_input_only(original, allow_fixture):
    outcome = pre.observe(sources(), PIN, DXIL, original)
    assert outcome == pre.Observation(pre.Status.SOURCE_PRELINK_HEADER_MATCH_ONLY, sha256(original.header).hexdigest())
    with pytest.raises(TypeError):
        bool(outcome)
    assert not isinstance(outcome, (e1.Build, e1.Launch, e1.Result, pe.StaticDxilObservation))
    key = replace(KEY, slot="original/dxr-b")
    assert pre.observe(sources(), replace(PIN, key=key), DXIL,
                       replace(original, key=key)).status is outcome.status


def test_retail_checker_rejects_test_shader(original):
    assert pre.observe(sources(), PIN, DXIL, original).status is pre.Status.INVALID
    assert pre.observe(None, None, None, original).status is pre.Status.INVALID


@pytest.mark.parametrize("index", range(4))
def test_unavailable_only_after_validating_supplied_inputs(original, allow_fixture, index):
    items = [sources(), PIN, DXIL, original]
    items[index] = None
    assert pre.observe(*items).status is pre.Status.UNAVAILABLE


@pytest.mark.parametrize("index", range(5))
def test_each_original_source_and_extent_required(original, allow_fixture, index):
    src = list(sources())
    src[index] += b" "
    assert pre.observe(tuple(src), None, None, None).status is pre.Status.INVALID
    assert pre.observe(sources(inspection=True), PIN, DXIL, original).status is pre.Status.INVALID


def test_receipt_context(original, allow_fixture):
    for k in (replace(KEY, revision="b"*40), replace(KEY, slot="original/dxr-b"),
              replace(KEY, artifact_id=4), replace(KEY, attempt=2), replace(KEY, run=6)):
        assert pre.observe(None, replace(PIN, key=k), None, original).status is pre.Status.INVALID
    for k in (replace(KEY, slot="original/common"), replace(KEY, artifact_id=True),
              replace(KEY, source_blobs=tuple(reversed(KEY.source_blobs)))):
        assert pre.observe(None, replace(PIN, key=k), None, None).status is pre.Status.INVALID
    assert pre.observe(None, PIN, None, replace(original, build_origin_sha256="b"*64)).status is pre.Status.INVALID
    assert pre.observe(None, replace(PIN, dxil_sha256="b"*64), DXIL, None).status is pre.Status.INVALID
    assert pre.observe(None, replace(PIN, dxil_sha256="b"*64), None, original).status is pre.Status.INVALID
    assert pre.observe(None, None, b"wrong", None).status is pre.Status.INVALID


def test_known_wire_control(original, allow_fixture):
    table = original.header.split(b"kFilmRayBounds[]={\n")[1].split(b"\n};", 1)[0].split(b",\n")
    rows = [struct.pack("<6f", *(float(t[:-1]) for t in row[1:-1].split(b","))) for row in table]
    assert len(rows) == 17 and sum(map(len, rows)) == 408
    assert sha256(b"".join(rows)).hexdigest() == "99b266e05e1285dea3bd85ae7536d9fdb033706ebf541f0fac677505c57d03c1"
    assert sha256(rows[1]+rows[0]+b"".join(rows[2:])).hexdigest() == "b89b9cb44ed87e82d9c267c9d7fc8d3653a104cdd6e0cc8ebed42b9f3d6d4f51"
    reordered = original.header.replace(table[0]+b",\n"+table[1], table[1]+b",\n"+table[0], 1)
    assert reordered != original.header
    assert pre.observe(None, None, None, replace(original,header=reordered)).status is pre.Status.INVALID


@pytest.mark.parametrize("change", ["coordinate", "allocation-is-acceptance", "scene", "prepared", "type",
                                     "symbol", "duplicate-shader", "suffix", "infix", "changed-shader",
                                     "bad-token", "line-break", "leading-zero", "crlf", "extra-comma"])
def test_whole_header_not_tokens_or_digest_only(original, allow_fixture, change):
    h = original.header
    old, new = {
        "coordinate": (b"-5.218f", b"-5.217f"),
        "allocation-is-acceptance": (b"67108864ull", b"16777216ull"),
        "scene": (b"SCENE_TABLE 0", b"SCENE_TABLE 1"),
        "prepared": (b"PREPARED_TABLE 0", b"PREPARED_TABLE 1"),
        "type": (b"D3D12_RAYTRACING_AABB", b"DifferentBounds"),
        "symbol": (b"kFilmRayBounds", b"kOtherRayBounds"),
        "duplicate-shader": (b"\n};\ninline constexpr unsigned char", b"\n};\ninline constexpr unsigned char otherShader[]={0};\ninline constexpr unsigned char"),
        "suffix": (h[-4:], h[-4:]+b"#undef NW_FILM_AS_BUDGET\n"),
        "infix": (b"#include <d3d12.h>", b"#include <d3d12.h>\n#define extra 1"),
        "changed-shader": (b"0x44,0x58", b"0x40,0x58"),
        "bad-token": (b"0x44,0x58", b"0x44 0x58"),
        "line-break": (b"0x44,0x58", b"0x44,\n0x58"),
        "leading-zero": (b"0x44,0x58", b"0x044,0x58"),
        "crlf": (b"\n", b"\r\n"),
        "extra-comma": (h[-4:], b",\n};\n")
    }[change]
    mutated = h + b"#undef NW_FILM_AS_BUDGET\n" if change == "suffix" else (
        h[:-4]+b",\n};\n" if change == "extra-comma" else h.replace(old,new,1))
    assert mutated != h
    bad = replace(original,header=mutated)
    assert pre.observe(None, None, None, bad).status is pre.Status.INVALID
    assert pre.observe(sources(), PIN, DXIL, bad).status is pre.Status.INVALID


def test_policy_thresholds_are_not_measurements(original, allow_fixture, monkeypatch):
    settings_policy = pre.film_resources.policy
    monkeypatch.setattr(pre.film_resources, "policy", lambda r: {**settings_policy(r), "max_acceleration_bytes":16777216})
    assert pre.observe(sources(), None, None, None).status is pre.Status.INVALID
    monkeypatch.setattr(pre.film_resources, "policy", settings_policy)
    lower = pre.nw13_evidence.select_lowering
    def changed(*args):
        d = lower(*args)
        return {**d, "budgets":{**d["budgets"], "max_as_bytes":67108864}}
    monkeypatch.setattr(pre.nw13_evidence, "select_lowering", changed)
    assert pre.observe(sources(), None, None, None).status is pre.Status.INVALID
