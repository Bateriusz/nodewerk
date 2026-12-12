"""Additive source and capture fixtures; these tests never claim a Windows observation."""
from copy import deepcopy
from pathlib import Path
import struct
import subprocess
import sys

import pytest

from tools.ci import start004_small_contract as small


IDENTITY = {"revision": "a"*40, "tree": "b"*40}


def sources():
    baseline, edited = small.stock.neutral_documents()
    mutant = deepcopy(edited)
    small.store(mutant, small.track(edited=True, wrong=True))
    return dict(zip(small.ROLES, (baseline, edited, mutant), strict=True))


def test_exact_registered_ordinary_sources_and_integer_endpoints():
    raw, scope = small.source_payload(IDENTITY)
    assert list(raw) == list(small.ROLES) and len(set(map(small.sha, raw.values()))) == 3
    assert scope["format"] == small.SOURCE_API and not scope["enabled"] and scope["identity"] == IDENTITY
    assert scope["extent"] == [64, 48] and scope["fence_ms"] == 5000 and scope["tick"] == 10000
    assert list(scope["projection"].values()) == [
        {"phase_q16": 16384, "x_q16": 0}, {"phase_q16": 16384, "x_q16": 28672},
        {"phase_q16": 3641, "x_q16": 0}]
    documents = sources()
    trusted, mutant = (small.stock.raster.lower_program(documents[role]) for role in small.ROLES[1:])
    with pytest.raises(ValueError, match="projection_windows"):
        small.stock.only_changed_role(trusted, mutant, "RasterVS")


@pytest.mark.parametrize("case", ["wrong-clock", "wrong-endpoint", "wrong-extent", "altered-all"])
def test_wrong_source_delta_is_rejected_before_any_capture(case):
    docs = sources()
    if case == "wrong-clock":
        row = small.descriptors(docs["neutral-wrong-clock"])
        row["windows"][0]["local_begin"] = 8332
        small.store(docs["neutral-wrong-clock"], row)
    elif case == "wrong-endpoint":
        row = small.descriptors(docs["neutral-edited"])
        row["end_q16"] = 139265
        small.store(docs["neutral-edited"], row)
    elif case == "wrong-extent":
        docs["neutral-edited"].settings["nw06_output_width"] = "66"
    else:
        for doc in docs.values():
            doc.nodes["light"].params["range"] = ["32"]
    with pytest.raises(ValueError, match="track delta|extent|pinned ordinary"):
        small.check_sources(docs)


def frame(code, *, bad=None):
    data = []
    for y in range(small.HEIGHT):
        for x in range(small.WIDTH):
            visible = 28 <= x < 36 and 20 <= y < 28 and bad != "empty"
            rgb = [c / 255 for c in code] if visible else [0., 0., 0.]
            alpha = 1.
            if bad == "nan" and x == 28 and y == 20:
                rgb[0] = float("nan")
            if bad == "transparent" and x == 28 and y == 20:
                alpha = 0.
            data.append(struct.pack("<4f", *rgb, alpha))
    return b"".join(data)


def observed(tmp_path):
    _, source = small.source_payload(IDENTITY)
    result = {"format": small.CAPTURE_FIXTURE_API, "source_digest": source["digest"], "observations": []}
    for index, role in enumerate(small.ROLES):
        code = (192, 0, 0) if role == "neutral-edited" else (0, 0, 96)
        raw = frame(code)
        (tmp_path / (role + ".rgba32f")).write_bytes(raw)
        result["observations"].append({
            "role": role, "ordinal": index, "tick": small.TICK, "outcome": "capture-retired",
            "source_sha256": source["sources"][role], "reader_sha256": "f"*64,
            "package_sha256": str(index + 1)*64, "frame_sha256": small.sha(raw)})
    return result


def test_wrong_clock_blue_is_valid_before_specific_red_rejection(tmp_path):
    info = small.verify_fixtures(IDENTITY, observed(tmp_path), tmp_path)
    proof = info["evidence"]
    assert info["format"] == small.REVIEW_API and not info["enabled"]
    assert "no native or Windows qualification" in info["claim"]
    assert proof["neutral"]["expected_rgb8"] == proof["neutral-wrong-clock"]["expected_rgb8"] == [0, 0, 96]
    assert proof["neutral-edited"]["expected_rgb8"] == [192, 0, 0]
    assert proof["neutral-wrong-clock"]["finite_opaque_pixels"] == 3072
    assert proof["negative"] == {"rejected": True, "cause": "authored red endpoint color",
                                 "first_rejected_pixel": 20*64+28,
                                 "first_differing_byte": (20*64+28)*16}


@pytest.mark.parametrize("case", ["timeout", "missing", "sha", "nan", "transparent", "empty", "red",
                                  "stale-tree", "wrong-role", "wrong-tick", "foreign-reader", "alias-package",
                                  "extra-file", "changed-version", "wrong-source"])
def test_failed_or_unrelated_observation_never_counts_as_clock_negative(tmp_path, case):
    receipt = observed(tmp_path)
    row = receipt["observations"][2]
    raw_path = tmp_path / "neutral-wrong-clock.rgba32f"
    identity = IDENTITY
    if case == "timeout":
        row["outcome"] = "timeout"
    elif case == "missing":
        raw_path.unlink()
    elif case == "sha":
        row["frame_sha256"] = "e"*64
    elif case in ("nan", "transparent", "empty", "red"):
        raw = frame((192, 0, 0)) if case == "red" else frame((0, 0, 96), bad=case)
        raw_path.write_bytes(raw)
        row["frame_sha256"] = small.sha(raw)
    elif case == "stale-tree":
        identity = IDENTITY | {"tree": "c"*40}
    elif case == "wrong-role":
        row["role"] = "neutral"
    elif case == "wrong-tick":
        row["tick"] = 10001
    elif case == "foreign-reader":
        row["reader_sha256"] = "d"*64
    elif case == "alias-package":
        row["package_sha256"] = receipt["observations"][0]["package_sha256"]
    elif case == "extra-file":
        (tmp_path / "foreign.rgba32f").write_bytes(b"unexpected")
    elif case == "changed-version":
        receipt["format"] = "nodewerk.start004-small-qualified-claim.v1"
    else:
        row["source_sha256"] = "c"*64
    with pytest.raises(ValueError):
        small.verify_fixtures(identity, receipt, tmp_path)


def test_unapproved_workflow_invocation_fails_before_source_stage(tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    root = Path(__file__).resolve().parents[1]
    out = tmp_path / "never-created"
    resp = subprocess.run([sys.executable, "-m", "tools.ci.start004_small_contract", "stage",
                           "--directory", str(out), "--revision", "a"*40, "--tree", "b"*40],
                          cwd=root, text=True, capture_output=True, timeout=15)
    assert resp.returncode and "not a workflow entry" in resp.stderr
    assert not out.exists()
