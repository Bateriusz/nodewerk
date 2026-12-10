from __future__ import annotations

import hashlib
import json
from pathlib import Path
import struct
import sys
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
import audio_demo_capture
import nw12a_side_archive as archive
import nw12a_side_verify as facts
import nw12a_verdict as verdict


def _zip(path, rows):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as out:
        for name, value in rows:
            out.writestr(name, value)


def test_bounded_data_zip_accepts_only_named_regular_members(tmp_path):
    p = tmp_path / "members.zip"
    _zip(p, [("receipt.json", b"x"), ("preview/a.png", b"xx")])
    assert archive.read_members(p, {"receipt.json": 1, "preview/a.png": 2}) == {
        "receipt.json": b"x", "preview/a.png": b"xx"}
    with pytest.raises(ValueError, match="named bound"):
        archive.read_members(p, {"receipt.json": 1, "preview/a.png": 1})
    with pytest.raises(ValueError, match="missing"):
        archive.read_members(p, {"receipt.json": 1, "preview/a.png": 2, "one-more": 3})


@pytest.mark.parametrize("names", [
    ("../escape",), ("/absolute",), ("preview\\escape.png",), ("preview//b.png",),
    ("preview/a.png", "PREVIEW/A.png"), ("preview/a.png", "preview/a.png"),
])
def test_bad_archive_paths_and_duplicates_fail_closed(tmp_path, names):
    p = tmp_path / "malformed.zip"
    _zip(p, [(name, b"don't run") for name in names])
    with pytest.raises(ValueError, match="unsafe or duplicate"):
        archive.read_members(p, {}, exact=False)


def test_unknown_reserved_generated_input_cannot_hide_behind_frozen_peer_scope(tmp_path):
    p = tmp_path / "mixed.zip"
    _zip(p, [("nw12a/receipt", b"x"), ("nw12a/unadvertised", b"y"), ("generic/peer", b"z")])
    with pytest.raises(ValueError, match="closed membership"):
        archive.read_members(p, {"nw12a/receipt": 4}, exact=False, reserved_prefix="nw12a/")


def _fake_overlay(*, memory=b"actual valid structured bytes"+b"\x00"*80, manifest=b"{}"):
    pe = bytearray(256)
    pe[:2] = b"MZ"
    struct.pack_into("<I", pe, 0x3c, 64)
    pe[64:70] = b"PE\0\0\x64\x86"
    pe[88:90] = b"\x0b\x02"
    footer = struct.pack("<8sIQQ32s32s", b"NWEMB1\0\0", 1, len(memory), len(manifest),
                         hashlib.sha256(memory).digest(), hashlib.sha256(manifest).digest())
    return bytes(pe) + memory + manifest + footer


def test_read_only_overlay_rejects_mutated_pe_and_manifest_tail():
    raw = _fake_overlay()
    assert archive.open_overlay(raw)[2] == b"{}"
    other = bytes([0]) + raw[1:]
    with pytest.raises(ValueError, match="PE envelope"):
        archive.open_overlay(other)
    with pytest.raises(ValueError, match="footer|hash"):
        archive.open_overlay(raw[:-1] + bytes([raw[-1] ^ 1]))
    with pytest.raises(ValueError, match="embedded"):
        archive.open_overlay(raw + b"hidden")


def _runtime_step_fixture(roles=None):
    run, attempt, plan = 501, 2, "a"*64
    names = {"runtime": verdict.UPLOADS["runtime"],
             "release": verdict.UPLOADS["release"], "preview": verdict.UPLOADS["preview"]}
    steps = []
    for i, role in enumerate(roles or names):
        steps += [
            {"name": names[role], "number": 2*i+1, "conclusion": "success",
             "started_at": "2026-12-10T18:24:00Z", "completed_at": "2026-12-10T18:24:20Z"},
            {"name": f"Ready nw12a-{role} {plan} {700+i} " + "b"*64,
             "number": 2*i+2, "conclusion": "success"},
        ]
    return plan, run, attempt, [{"name":"generated-runtime", "run_id":run, "run_attempt": attempt,
                                 "conclusion": "success", "steps": steps}]


def test_named_successful_upload_requires_current_attempt_job_and_one_later_marker():
    plan, run, attempt, jobs = _runtime_step_fixture()
    marker = verdict._role_marker(jobs, role="release", plan=plan, run=run, attempt=attempt, required=True)
    assert marker and marker[:2] == (701, "b"*64)
    with pytest.raises(ValueError, match="exact-attempt"):
        verdict._role_marker(jobs, role="release", plan=plan, run=run, attempt=attempt+1, required=True)
    jobs[0]["steps"].append(dict(jobs[0]["steps"][3]))
    with pytest.raises(ValueError, match="duplicate"):
        verdict._role_marker(jobs, role="release", plan=plan, run=run, attempt=attempt, required=True)
    jobs[0]["steps"] = jobs[0]["steps"][:3]
    with pytest.raises(ValueError, match="missing successful"):
        verdict._role_marker(jobs, role="release", plan=plan, run=run, attempt=attempt, required=False)


def test_official_artifact_must_belong_to_current_upload_window_and_exact_name():
    plan, run, attempt, jobs = _runtime_step_fixture()
    mark = verdict._role_marker(jobs, role="preview", plan=plan, run=run, attempt=attempt, required=True)
    class Api:
        def get(self, path):
            assert path == "/actions/artifacts/702"
            return {"id":702, "name":"current-preview", "expired":False, "workflow_run":{"id":run},
                    "digest":"sha256:"+"b"*64, "created_at": self.created}
        created = "2026-12-10T18:24:10Z"
    api = Api()
    assert verdict._bind_artifact(api, name="current-preview", marker=mark, run=run,
                                 start="2026-12-10T18:22:00Z")[0]["id"] == 702
    api.created = "2026-12-10T18:23:59Z"
    with pytest.raises(ValueError, match="stale"):
        verdict._bind_artifact(api, name="current-preview", marker=mark, run=run,
                               start="2026-12-10T18:22:00Z")


def test_exact_tracked_legacy_source_is_independently_interpreted_not_imported(tmp_path, monkeypatch):
    assets, song, roles, authored = facts.expected_source(ROOT)
    assert assets == ROOT / "fixtures/nw12a"
    assert song.startswith(b"NWAS") and len(roles) == 2*len(authored["cues"])+4
    for role, (_, record) in roles.items():
        pid = role.split(":")[0]
        if pid == "release":
            assert record["first_pixel"].endswith(",00000000,00000000,3f800000")
    assert tuple(roles["diagnostic"][1]["capture_ticks"]) == audio_demo_capture.CAPTURE_TICKS


def test_png_archive_matches_real_producer_format_and_rejects_unexpected_tail(tmp_path):
    p = tmp_path / "small.png"
    audio_demo_capture.write_png(p, bytes(range(18)), 3, 2)
    raw = p.read_bytes()
    assert archive.read_png(raw,3,2) == bytes(range(18))
    with pytest.raises(ValueError, match="dimensions"):
        archive.read_png(raw,2,3)
    with pytest.raises(ValueError, match="tail"):
        archive.read_png(raw+b"untrusted bytes",3,2)


def test_sheet_labels_and_order_rebuilt_from_actual_exact_frames(tmp_path):
    assets, _, _, _ = facts.expected_source(ROOT)
    ticks = audio_demo_capture.CAPTURE_TICKS
    preview, receipts, thumbs = {}, [], []
    for i, tick in enumerate(ticks):
        left, right = bytes((0, i, 0)), bytes((16, i, 10))
        rgb = (left*960 + right*960)*1080
        name = f"frame-{tick:07d}.png"
        p = tmp_path / name
        audio_demo_capture.write_png(p,rgb,1920,1080)
        preview[name] = p.read_bytes()
        samples = (left*64 + right*64)*72
        receipts.append({"tick":tick,"png":name,"width":1920,"height":1080,
                         "png_sha256":archive.sha(preview[name]),"rgb8_sha256":archive.sha(rgb),
                         "interior_sha256":archive.sha(samples),"interior_distinct_colors":2})
        thumbs.append((tick,audio_demo_capture.thumbnail(rgb,1920,1080)[0]))
    p = tmp_path / "contact-sheet.png"
    audio_demo_capture.contact_sheet(p,thumbs,216)
    preview[p.name] = p.read_bytes()
    archive.preview_decodes(preview, receipts, ticks, (assets/"glyphs.txt").read_bytes())
    # A perfectly shaped screenshot with plausible but swapped thumbnails/labels
    # - and its own good PNG checksum - is refused independently.
    audio_demo_capture.contact_sheet(p, list(reversed(thumbs)),216)
    preview[p.name] = p.read_bytes()
    with pytest.raises(ValueError, match="reorders or relabels"):
        archive.preview_decodes(preview, receipts, ticks, (assets/"glyphs.txt").read_bytes())


def test_complete_workflow_preserves_separate_roles_after_actual_runtime_before_terminal_verdict():
    workflow = (ROOT / ".github/workflows/ci.yml").read_text()
    runtime = workflow.index("Smoke-test exact NW12A release and chapters")
    release = workflow.index("Upload exact explicitly requested NW12A Windows runnable bundle")
    preview = workflow.index("Upload exact explicitly requested NW12A eleven-shot offline preview")
    verdict_step = workflow.index("Independently verify NW12A side archives and exact hosted proof")
    finale = workflow.index("name: Qualified")
    assert runtime < release < preview < verdict_step < finale
    assert "nw12a_side_proof.delivery == 'examples'" in workflow[release:verdict_step]
    assert "name: nw09-examples-" in workflow[preview:verdict_step]
    assert "-I -B -S" in workflow[verdict_step:finale]
    assert "Refuse incomplete NW12A hosted qualification" not in workflow
