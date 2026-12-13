"""Finite two-group source and staged arithmetic controls."""
from pathlib import Path
import json
import struct
import sys
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import nw06_static_group as groups
import nwp_retained_geometry_recipe as reader
from nwp_package import ParameterRecord

IDENTITY = [1, 1, 1, 0, 0, 0, 0, 0, 0]


def assembly(kind="box", n=1, flags=0):
    primitive = dict(kind=kind, id=1, flags=flags, tessellation=[n, 1, 1], srt=IDENTITY.copy())
    placement = dict(prototype=1, steps=[], material=2, source_pass=4)
    return dict(version=3, prototypes=[primitive], placements=[placement], transform=IDENTITY.copy())


def packed(group):
    raw = groups.payload(group, 0, 10)
    p = ParameterRecord(150, "nw.buffer.init.150", "retained_geometry_recipe_v1",
                        "initialization", len(raw)//4, raw)
    return reader.decode(p, static_group=True).tables


def positive_x_face(raw):
    group = groups.assembly(raw)
    proto = group["prototypes"][0]
    face, keys = next((i, k) for i, k in enumerate(groups.topology(proto)) if k[0][0][3] == 1)
    return groups.evaluate_face(proto, face, keys, group["placements"][0]["steps"], group["transform"])


def test_staged_geometric_cross_and_final_only_normalization():
    raw = assembly()
    raw["prototypes"][0]["srt"] = [.3, 1, 1, 0, 0, .125, .1, .2, 0]
    raw["placements"][0]["steps"] = [dict(op="uv_project", srt=IDENTITY)]
    points, uv, _ = positive_x_face(raw)
    assert points[0] == (.5596194267272949, -.04748736321926117, .5)
    assert uv[0][:2] == (.5596194267272949, -.5)  # Y wins the one-ULP near tie.
    raw["prototypes"][0]["srt"] = [.3, 1.7, .6, 0, 0, .125, 0, 0, 0]
    srt = [1.1, .4, 2.2, 0, .125, 0, 0, 0, 0]
    raw["placements"][0]["steps"] = [dict(op="position_srt", mask=0, srt=srt)]
    raw["transform"] = [.7, 1.3, 1.6, .125, 0, 0, 0, 0, 0]
    _, _, normals = positive_x_face(raw)
    assert struct.pack("<3f", *normals[0]) == struct.pack("<3I", 0x3ed8cf4f, 0x3f420f07, 0x3efdf924)


def test_signed_words_and_uv_only_scale_are_source_data():
    raw = assembly("cylinder", 32, 2)
    raw["prototypes"][0]["srt"][6] = -0.
    raw["placements"][0]["steps"] = [
        dict(op="position_srt", mask=0, srt=IDENTITY),
        dict(op="uv_project", srt=[-0., 2.2351741790771484e-8, 1, 0, 0, 0, 0, 0, 0])]
    text = json.dumps(raw).replace("-0.0", "-0")
    group = groups.parse_assembly(text, "mesh")
    tables = packed(group)
    assert tables["Scale"][2] == (0x80000000, 0x32c00000, 0x3f800000)
    assert [t[0] for t in tables["Translation"]] == [0x80000000, 0, 0]
    assert all(0x80000000 not in row for row in tables["Rotation"])
    proto = group["prototypes"][0]
    _, uv, _ = groups.evaluate_face(proto, 0, next(groups.topology(proto)),
                                    group["placements"][0]["steps"], group["transform"])
    assert uv[0][1] == -2.2351741790771484e-8
    with pytest.raises(ValueError, match="duplicate key"):
        groups.parse_assembly(text.replace('"version": 3', '"version": 3, "version": 3'), "mesh")


def test_complete_fans_origin_modes_smooth_sides_and_hard_caps():
    for sides in (3, 4, 8, 16, 32):
        for flags in (0, 2):
            group = groups.assembly(assembly("cylinder", sides, flags))
            assert group["triangles"] == len(packed(group)["TriangleFace"]) == 4*sides
            proto = group["prototypes"][0]
            seen = set()
            for face, keys in enumerate(groups.topology(proto)):
                points, uv, normals = groups.evaluate_face(proto, face, keys, (), group["transform"])
                seen.update(points)
                if face < sides:
                    assert [(p[1], v[1]) for p, v in zip(points, uv)] == [
                        (top-(0 if flags else .5), 1-top) for top in (1, 0, 0, 1)]
                    assert normals[0] != normals[3]
                    if face == sides-1:
                        assert uv[0][0] == 1
                    if face == 0:
                        assert uv[3][0] == 0
                else:
                    assert normals == [(0., 1. if face < 2*sides else -1., 0.)]*3
            assert len(seen) == 2*sides+2


def test_reject_unsupported_sources_and_preflight_aggregate_before_expansion():
    for raw in (assembly("grid"), assembly("cylinder8", 8), assembly("cylinder", 2),
                assembly("cylinder", 33), assembly("cylinder", 3, 1), dict(assembly(), range_order=[])):
        with pytest.raises(ValueError):
            groups.assembly(raw)
    raw = assembly()
    for val in (0, -1, True, 1e-40, float("inf")):
        raw["prototypes"][0]["srt"][0] = val
        with pytest.raises(ValueError):
            groups.assembly(raw)
    raw = assembly("cylinder", 32)
    raw["placements"] *= 65
    group = groups.assembly(raw)
    with pytest.raises(ValueError, match="aggregate"):
        groups.check_totals([group, group])
    raw = assembly()
    raw["placements"][0]["steps"] = [dict(op="position_srt", mask=0, srt=[4096]*3+[0]*6)]*12
    with pytest.raises(ValueError, match="nonfinite binary32"):
        groups.checked_radius(groups.assembly(raw))
