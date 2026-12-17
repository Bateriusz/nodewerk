"""Portable only: no DXC, process, device, or actual WARP qualification."""
import sys
from dataclasses import replace
from hashlib import blake2s
from pathlib import Path
import struct

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/ci/pr_focused"))
import neutral_rgt1_init as witness
from test_nw03_package_contract import make_dxil_container


def fake_container(role):
    # Vary only the structural dummy container identity; never execute these bytes.
    stages = {"cs_6_0": 5, "vs_6_0": 1, "ps_6_0": 0}
    raw = make_dxil_container(shader_type=stages[role.generated.target])
    identity = blake2s(str(role.shader_id).encode(), digest_size=16).digest()
    return raw[:4] + identity + raw[20:]


@pytest.fixture(scope="module")
def arms():
    models = [witness.model_of(witness.source_leaf(flags), fake_container, release=False)
              for flags in (9, 11)]
    return models, tuple(map(witness.wire.encode_package, models))


def test_source_admission_projects_all_eight_slots_and_keeps_one_owned_buffer(arms):
    _, raw = arms
    a, b = witness.admit_pair(*raw, fake_container, release=False)
    assert a.package_bytes is raw[0] and b.package_bytes is raw[1]
    assert tuple(slot for slot, _ in a.writer_sha256) == tuple(sorted(witness.GEOMETRY_WRITERS))
    assert a.writer_sha256 == b.writer_sha256
    assert a.package_sha256 != b.package_sha256
    leaves = [witness.source_leaf(flags) for flags in (9, 11)]
    assert all(a.generated.hlsl == b.generated.hlsl for a, b in zip(leaves[0].shaders, leaves[1].shaders, strict=True))


def test_valid_wrong_peer_rejects_before_preview(arms):
    models, raw = arms
    shaders = witness.roster(models[1].shaders, "shader_id")
    bad = replace(models[1], shaders=tuple(replace(s, blob=shaders[601].blob)
                  if s.shader_id == 604 else s for s in models[1].shaders))
    mutated = witness.wire.encode_package(bad)
    decoded = witness.wire.decode_package(mutated, allow_dev=True)
    assert witness.actual_writers(decoded).keys() == witness.GEOMETRY_WRITERS
    launches = []
    with pytest.raises(ValueError, match="actual writer 604 differs"):
        launches.extend(witness.admit_pair(raw[0], mutated, fake_container, release=False))
    assert launches == []


def test_foreign_arm_and_literal_package_reject_before_preview(arms):
    _, raw = arms
    with pytest.raises(ValueError, match="differs from closed source"):
        witness.admit_pair(raw[0], raw[0], fake_container, release=False)
    literal = witness.model_of(witness.source_leaf(9, typed=False), fake_container, release=False)
    with pytest.raises(ValueError, match="differs from closed source"):
        witness.admit(9, witness.wire.encode_package(literal), fake_container, release=False)


def authored_capture(flags):
    def row(values):
        return struct.pack("<8f", *values)
    return b"".join(map(row, ((0,) * 8,) * 24 + tuple(witness.box_rows(flags))))


def test_exact_capture_oracle_and_resealed_a_as_b():
    indices = struct.pack("<60I", *range(60))
    a, b = map(authored_capture, (9, 11))
    witness.compare_captures(a, indices, b, indices)
    last_chart = 24 + 30
    assert struct.unpack_from("<8f", a, last_chart*32) == (-.5,-.5,.5,0,-1,0,0,1)
    assert struct.unpack_from("<8f", b, 24*32) == (.5,-.5,.5,0,0,1,3,1)
    with pytest.raises(ValueError, match="flags 11"):
        witness.compare_captures(a, indices, a, indices)
    with pytest.raises(ValueError, match="wrong identity indices"):
        witness.compare_captures(a, indices, b, indices[:-4] + b"\0" * 4)
    with pytest.raises(ValueError, match="byte extent"):
        witness.compare_captures(a, indices, b[:-1], indices)


def test_authentication_clock_debits_bootstrap_and_rejects_future_or_late(monkeypatch):
    import neutral_rgt1_init_windows as owned

    start = 1797478000000
    monkeypatch.setenv("NW_CI_FOCUSED_STARTED_MS", str(start))
    monkeypatch.setattr(owned.time, "time", lambda: start / 1000 + 125)
    monkeypatch.setattr(owned.time, "monotonic", lambda: 2000.0)
    clock = owned.Clock.enter()
    assert clock.end(680) == 2555 and clock.end(700) == 2575
    monkeypatch.setattr(owned.time, "time", lambda: start / 1000 + 132)
    assert clock.now() == 2007
    monkeypatch.setattr(owned.time, "time", lambda: start / 1000 - 1)
    with pytest.raises(ValueError, match="invalid or expired"):
        owned.Clock.enter()
    monkeypatch.setattr(owned.time, "time", lambda: start / 1000 + 680)
    with pytest.raises(ValueError, match="invalid or expired"):
        owned.Clock.enter()
    monkeypatch.delenv("NW_CI_FOCUSED_STARTED_MS")
    with pytest.raises(ValueError, match="clock missing"):
        owned.Clock.enter()


def test_owner_refuses_insufficient_retirement_reservation(tmp_path, monkeypatch):
    import neutral_rgt1_init_windows as owned

    calls = []
    monkeypatch.setattr(owned.bounded_build, "run_command", lambda *a, **k: calls.append(a))
    family = owned.bounded_build.BuildFamily(clock=lambda: 6.0)
    with pytest.raises(ValueError, match="before owner spawn"):
        owned.owned(family, "fixture", ["must-not-launch"], 15.0, 10.0,
                    stdout=tmp_path / "out", stderr=tmp_path / "err")
    assert calls == [] and list(tmp_path.iterdir()) == []
