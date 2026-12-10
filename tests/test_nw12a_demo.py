"""NW-12A portable contracts; genuine DXIL/PE/WARP validation is in the Windows gate."""

from __future__ import annotations

import json
import re
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import wave

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import audio_demo as demo
import audio_song
import nw03_compiler as compiler
import nw05_optimizer as optimizer
import nwp_package as nwp

from test_nw05_export import _make_dxc


def test_motion_reconstruction_is_continuous_and_effects_use_the_absolute_clock():
    story = demo.load_story()
    clock = lambda tick: demo.motion_tick(story, tick)
    assert story["duration_ticks"] / 48000 == 48
    focus = [1056000, 1200000, 1296000, 1392000]
    for boundary in focus:
        assert abs(clock(boundary) - clock(boundary - 1)) <= 1
        assert abs(clock(boundary + 1) - clock(boundary)) <= 1
    start, freeze, reverse, forward = focus
    assert clock(start) == start
    assert clock(start + 800) == start + 200
    assert clock(freeze) == clock(freeze + 48000) == clock(reverse)
    assert clock(reverse + 800) == clock(reverse) - 400
    assert clock(forward + 800) == clock(forward) + 800
    cues = demo.cue_frames(story)
    assert [row["id"] for row in cues] == [
        "teleport", "door_impact", "shot_one", "impact_one", "shot_two", "impact_two",
        "escape", "exit", "disruptor", "stun", "finale",
    ]
    assert all(row["sample"] == row["output_frame"] * 800 == row["tick"] for row in cues)
    assert next(row["tick"] for row in cues if row["id"] == "escape") < 34 * 48000
    assert len({row["sample"] for row in cues}) == len(cues)
    cue_times = {cue["id"]: cue["tick"] for cue in cues}
    assert cue_times["escape"] < cue_times["exit"] < cue_times["disruptor"] < cue_times["stun"] < cue_times["finale"]
    shader = demo.story_sources(story)[6]
    for row in cues:
        assert f"CUE_{row['id'].upper()} = {row['sample']}u;" in shader
    assert "StoryMotionTick" in shader
    assert "SceneVS" in shader


def test_score_override_accepts_notes_but_never_recordings(tmp_path):
    story = demo.load_story()
    sample = audio_song.decode_song(demo.song_payload(demo.SCORE, story))
    no_fx = audio_song.decode_song(demo.song_payload(demo.SCORE, story, include_effects=False))
    assert sample["duration_ticks"] == no_fx["duration_ticks"] == story["duration_ticks"]
    assert len(sample["events"]) - len(no_fx["events"]) == sum(map(len, demo.EFFECTS.values()))
    assert len(sample["events"]) <= 64
    file = tmp_path / "note-events.json"
    file.write_text(json.dumps({
        "version": 1, "title": "Local test score (synthetic)", "kind": "authorized_arrangement",
        "duration_ticks": story["duration_ticks"], "notes": [[800, 100, 440000, 1200]],
    }), encoding="utf-8")
    override = audio_song.decode_song(demo.song_payload(file, story))
    assert override["events"][0] == {"tick": 800, "duration": 100, "frequency_millihz": 440000, "gain": 1200}
    file.write_text(json.dumps({"audio_file": "music.wav"}), encoding="utf-8")
    with pytest.raises(ValueError, match="note-event"):
        demo.song_payload(file, story)
    file.write_bytes(b"RIFF\x00\x00")
    with pytest.raises(ValueError):
        demo.song_payload(file, story)


@pytest.mark.skipif(sys.platform == "win32", reason="native portable synth test is run on hosted Linux")
def test_each_scene_cue_starts_the_real_nw12_pcm_effect_on_its_capture_frame(tmp_path):
    assert shutil.which("c++"), "native offline compiler is required on portable CI"
    exe = tmp_path / "offline"
    subprocess.run(["c++", "-std=c++20", "-O2", "-I", str(ROOT / "src"),
                    str(ROOT / "src/audio/procedural_audio.cpp"), str(ROOT / "fixtures/audio/offline.cpp"),
                    "-o", str(exe)], check=True)
    story = demo.load_story()
    buffers = []
    for include in (False, True):
        data = tmp_path / "song.nwas"
        data.write_bytes(demo.song_payload(demo.SCORE, story, include_effects=include))
        wav, plan = tmp_path / "song.wav", tmp_path / "frames.csv"
        subprocess.run([str(exe), str(data), str(wav), str(plan)], check=True, timeout=20)
        with wave.open(str(wav), "rb") as stream:
            assert stream.getframerate() == 48000 and stream.getnframes() == story["duration_ticks"]
            buffers.append(stream.readframes(stream.getnframes()))
        plan_lines = plan.read_text(encoding="utf-8").splitlines()
        assert len(plan_lines) == 1 + story["duration_ticks"] // demo.FRAME_TICKS
    music, mix = buffers
    for cue in demo.cue_frames(story):
        tick = cue["sample"]
        assert music[(tick - 1) * 2:tick * 2] == mix[(tick - 1) * 2:tick * 2], cue
        assert struct.unpack_from("<h", music, tick * 2) != struct.unpack_from("<h", mix, tick * 2), cue
        assert plan_lines[1 + cue["output_frame"]] == f"{cue['output_frame']},{tick},{tick}"


def test_actual_exports_contain_live_main_audio_and_reachable_operator_chapters(tmp_path, monkeypatch):
    monkeypatch.setenv("NODEWERK_NW03_TEST_DIGEST", "1")
    dxc = str(_make_dxc(tmp_path / "test-dxc"))
    artifacts = demo._export_outputs(tmp_path / "export", score=demo.SCORE, template=None, dxc=dxc, test=True)
    assert list(artifacts) == ["neon-breach", "orbit-atlas", "portal-particles", "hotel-echo"]
    assert all(item.executable_bytes is None for item in artifacts.values()), "test output is not a native PE"
    main = artifacts["neon-breach"]
    song = demo.song_payload(demo.SCORE, demo.load_story())
    assert nwp.decode_package(main.package_bytes).audio_song == song
    assert main.manifest["audio"]["clock"] == "wasapi_endpoint"
    # Raster output is validated with native captures, not the fullscreen CPU oracle.
    assert not main.manifest.get("image_oracle_sha256")
    source_files = list((tmp_path / "export" / "neon-breach").glob("*.player.cpp"))
    assert len(source_files) == 1
    source = source_files[0].read_text(encoding="utf-8")
    assert "config.width = 1920u" in source and "config.height = 1080u" in source
    assert "audio_output.now_ticks()" in source
    assert "NW05_FIRST_PIXEL=" in source and "--headless" in source
    main_graph = compiler.load_graph(demo.GRAPH)
    optimized = optimizer.optimize_graph(main_graph)
    operators = {
        "nw.texture.noise2d", "nw.residency.generate_texture", "nw.mesh.torus",
        "nw.residency.generate_mesh", "nw.scene.instances", "nw.residency.generate_instances",
        "nw.material.standard", "nw.camera.curve", "nw.animation.twist",
        "nw.render.instanced", "nw.post.bloom", "nw.post.tonemap",
    }
    assert operators <= {node.operator_id for node in optimized.nodes}
    assert {node.operator_id for node in optimized.nodes} == demo.STORY_OPERATORS
    assert len(main.package.shaders) == 9
    assert any(ins.opcode == "frame.execute_indirect" for ins in main.package.frame)
    assert any(res.format == "DXGI_FORMAT_D32_FLOAT" for res in main.package.resources)
    assert any(res.usage == "rtv_srv" and res.width == demo.WIDTH and res.height == demo.HEIGHT
               for res in main.package.resources)
    assert not main.package.history
    assert not main.manifest.get("feature_requirements", {}).get("raytracing_tier")
    for name, state in (("portal-particles", "nw.particles.v1"), ("hotel-echo", "nw.feedback.image.v1")):
        package = nwp.decode_package(artifacts[name].package_bytes)
        assert len(package.history) == 1 and package.history[0].state_type == state
        assert package.audio_song is None
        assert any(instruction.opcode == "frame.simulation_step" for instruction in package.frame)
        assert any(instruction.opcode == "frame.present" for instruction in package.frame)


def _workflow_job(workflow: str, job_name: str):
    body = workflow.split(f"\n  {job_name}:\n", 1)[1]
    return re.split(r"^  [A-Za-z0-9_-]+:\s*$", body, maxsplit=1, flags=re.MULTILINE)[0]


def _job_steps(body: str):
    return re.split(r"(?m)(?=^    - (?:name|uses): )", body)


def _unique_step(job, text):
    steps = _job_steps(job)
    indices = [i for i, body in enumerate(steps) if text in body]
    assert len(indices) == 1, (text, indices)
    return indices[0], steps[indices[0]]


def test_demo_workflow_builds_smokes_then_publishes_the_transfer():
    # Order across exact jobs/dependencies and action data, not retired shell spelling.
    workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    producer = _workflow_job(workflow, "windows-native-proofs")
    waiting = _workflow_job(workflow, "generated-ready")
    runtime = _workflow_job(workflow, "generated-runtime")
    verdict = _workflow_job(workflow, "ci-verdict")
    build, build_step = _unique_step(producer, "tools/ci/nw12a_producer.py produce")
    seal, seal_step = _unique_step(producer, "tools/ci/payload.py seal generated")
    transfer, transfer_step = _unique_step(producer, "Upload current-head runtime-smoke inputs")
    mark, _ = _unique_step(producer, "Ready generated")
    assert build < seal < transfer < mark
    assert "nw12a_side_proof.required -eq $true" in build_step
    assert "id: generated" in seal_step and "steps.generated.outputs.digest" in transfer_step
    assert "uses: actions/upload-artifact@" in transfer_step
    assert "runs-on: windows-2025" in producer and "runs-on: windows-2025" in runtime
    assert re.search(r"(?m)^    - generated-ready$", runtime)
    assert "tools/ci/wait_oracle.py generated" in waiting
    assert "generated_terminal: ${{ steps.ready.outputs.generated_terminal }}" in waiting
    assert "actions: read" in waiting and "actions: read" not in runtime
    download, d = _unique_step(runtime, "Download authenticated generated by immutable artifact ID")
    verify, check = _unique_step(runtime, "tools/ci/payload.py verify generated")
    reopen, _ = _unique_step(runtime, "tools/ci/nw12a_producer.py verify-runtime-input")
    peers, p = _unique_step(runtime, "tools/ci/nw12a_delivery_guard.py")
    smoke, n = _unique_step(runtime, "tools/ci/nw12a_runtime.py --transfer")
    proof_upload, proof_step = _unique_step(runtime, "id: nw12a_runtime_proof")
    assert download < verify < reopen < peers < smoke < proof_upload
    assert "artifact-ids: ${{ needs.generated-ready.outputs.generated_id }}" in d
    assert "needs.generated-ready.outputs.generated_digest" in check
    assert "needs.generated-ready.outputs.generated_terminal" in p
    assert "nw12a_side_proof.required == true" in n and ".delivery ==" not in n
    assert "runtime-proof.json" in proof_step and ".delivery ==" not in proof_step
    for role, name in (("release", "nodewerk-nw12a-demo-windows"), ("preview", "nodewerk-nw12a-demo-preview")):
        upload, step = _unique_step(runtime, f"name: {name}-")
        marker, marker_step = _unique_step(runtime, f"Ready nw12a-{role}")
        assert proof_upload < upload < marker
        assert "uses: actions/upload-artifact@" in step
        for guard in (step, marker_step):
            assert ".delivery == 'examples'" in guard
            assert "steps.nw12a_peers.outcome == 'success'" in guard
            assert "steps.nw12a_runtime.outcome == 'success'" in guard
            assert "steps.nw12a_runtime_proof.outcome == 'success'" in guard
            assert "always()" not in guard
    _, generic = _unique_step(runtime, "Upload runnable NW-09 examples and Asteroid Tunnel")
    assert "nw09-examples-" in generic and "nw12a_side_proof" not in generic
    proof, verifier = _unique_step(verdict, "bootstrap.launch(snapshot_tree=authority.snapshot_tree")
    qualified, terminal = _unique_step(verdict, "name: Qualified")
    assert proof < qualified
    assert "nw12a_side_proof.required == true" in verifier and ".delivery ==" not in verifier
    assert "always()" not in terminal


def test_transfer_smoke_refuses_corrupt_or_extra_distribution_files(tmp_path):
    bundle = tmp_path / "bundle"
    (bundle / "chapters").mkdir(parents=True)
    files = ("neon-breach.exe", "README.txt", "PLAY-NEON-BREACH.cmd", "CUE-TABLE.json",
             *(f"chapters/{name}.exe" for name in demo.CHAPTERS))
    for name in files:
        (bundle / name).write_bytes(name.encode("ascii") + b" (structural test only)")
    sums = demo._distribution_hashes(bundle)
    (bundle / "SHA256SUMS.txt").write_text(sums, encoding="ascii")
    assert demo._distribution_hashes(bundle) == sums

    (bundle / "neon-breach.exe").write_bytes(b"wrong native artifact")
    with pytest.raises(ValueError, match="checksum mismatch"):
        demo.smoke_bundle(bundle)
    (bundle / "music.wav").write_bytes(b"unexpected file")
    with pytest.raises(ValueError, match="unexpected or incomplete"):
        demo.smoke_bundle(bundle)



def test_finale_text_replacement_is_bounded_and_does_not_change_audio(tmp_path):
    story = demo.load_story()
    default = demo.story_sources(story)
    song = demo.song_payload(demo.SCORE, story)
    finale = tmp_path / "my-local-finale.txt"
    finale.write_text("THE SIGNAL IS LOST.\nTHE AGENT IS GONE.\nROOM 07 IS CLOSED.\nEND OF FILE.\n", encoding="ascii")
    assert demo.story_sources(story, finale) != default
    assert demo.song_payload(demo.SCORE, story) == song
    finale.write_text("ONLY ONE LINE\n", encoding="ascii")
    with pytest.raises(ValueError, match="four uppercase"):
        demo.story_sources(story, finale)


def test_scene_specialization_is_scoped_and_restored_after_failure(tmp_path):
    original = demo.export.nw06_export.FIXED_SHADERS
    paths = []
    with pytest.raises(RuntimeError, match="intentional export failure"):
        with demo._story_specialization(demo.load_story()):
            changed = demo.export.nw06_export.FIXED_SHADERS
            assert {old.shader_id for old, new in zip(original, changed) if old != new} == {2, 6, 7, 9}
            for fixed in changed:
                if fixed.shader_id in demo.STORY_SHADER_FILES:
                    path = Path(fixed.source)
                    paths.append(path)
                    assert path.is_file()
                    assert "#include" not in path.read_text(encoding="ascii")
            raise RuntimeError("intentional export failure")
    assert demo.export.nw06_export.FIXED_SHADERS is original
    assert all(not path.exists() for path in paths)


def test_fixed_tick_pixel_probe_stays_on_explicit_nw12a_exports(monkeypatch, tmp_path):
    kwargs = {"package_sha256": "a" * 64, "manifest_sha256": "b" * 64}
    stock = demo.export.generate_player_source(**kwargs)
    film_manifest = {"retained": {"code": ["nw.shader.film"]}, "film_workload": {"profile": "production-v1"}}
    film = demo.export.generate_player_source(manifest=film_manifest, **kwargs)
    scoped = demo.export.generate_player_source(nw12a_fixed_probe=True, **kwargs)
    assert '"--probe-first-pixel"' not in stock + film
    assert '"--headless"' not in stock
    assert film.count('"--headless"') == 1 and '"--film-capture"' in film
    assert "--gpu-stage-profile" in film
    assert scoped.count('"--headless"') == 1
    assert scoped.count('"--probe-first-pixel"') == 1
    assert "config.headless && !has_explicit_tick" in scoped
    assert "emit_first_pixel && !config.headless" in scoped
    assert "image.size() < sizeof(rgba)" in scoped
    with pytest.raises(demo.export.ExportError, match="film player command ABI"):
        demo.export.generate_player_source(manifest=film_manifest, nw12a_fixed_probe=True, **kwargs)
    with pytest.raises(demo.export.ExportError, match="ordinary common generated player"):
        demo.export.export_graph(demo.GRAPH, tmp_path / "out", settings=demo.export.ExportSettings(
            nw12a_fixed_probe=True, frozen_embedded_specialization=True))
    monkeypatch.setattr(demo.export, "_template_build_configuration", lambda _: {"NW10_COMPACT_PACKAGE": "ON"})
    with pytest.raises(demo.export.ExportError, match="compact player command ABI"):
        demo.export.export_graph(demo.GRAPH, tmp_path / "out", settings=demo.export.ExportSettings(
            nw12a_fixed_probe=True, player_template=str(tmp_path / "player.exe")))
