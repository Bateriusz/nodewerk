"""Production receipt checks, independent of any historical diagnostic mode."""
from copy import deepcopy
from pathlib import Path
import json
from types import SimpleNamespace

import pytest

from test_nw20_cube_delivery import pe
import nw21_uhd_production_identity as identity

ROOT = Path(__file__).resolve().parents[1]


def test_linked_production_profiles_reject_changed_controls_or_receipt(tmp_path, monkeypatch):
    revision = "a" * 40
    baselines = {}
    real_uhd = []
    monkeypatch.setattr(identity, "verify_uhd", lambda raw: real_uhd.append(raw) or identity.MEASURED)

    def stage(profile, raw, exported=None, recorded_revision=revision):
        assets = tmp_path / f"cube-assets-{profile}"
        assets.mkdir(exist_ok=True)
        (assets / "the_cube.nwp").write_bytes(raw if exported is None else exported)
        directory = tmp_path / f"cube-delivery-{profile}"
        directory.mkdir(exist_ok=True)
        image = pe(raw)
        name = "the-cube.exe" if profile == "1080p" else f"the-cube-{profile}.exe"
        (directory / name).write_bytes(image)
        (directory / "cube-build.json").write_text(json.dumps({
            "revision": recorded_revision, "render_profile": profile,
            "render_extent": list(identity.cube.CUBE_EXTENTS[profile]),
            "score_sha256": identity.BASE_SCORE, "executable_sha256": identity.digest(image),
            "package_sha256": identity.digest(raw), "executable_bytes": len(image), "package_bytes": len(raw),
        }))

    for profile in identity.cube.CUBE_EXTENTS:
        baselines[profile] = profile.encode()
        stage(profile, baselines[profile])
    monkeypatch.setattr(identity, "NWP_CONTROLS",
                        {p: identity.digest(baselines[p]) for p in ("1080p", "1440p")})
    verdict = identity.verify(tmp_path, revision, pre_caption=True)
    assert verdict["unchanged_shader_count"] == 224
    assert verdict["profiles"]["2160p"]["file"] == "the-cube-2160p.exe"
    assert real_uhd == [baselines["2160p"]]
    stage("1440p", b"valid but different linked package")
    with pytest.raises(ValueError, match="control package is not byte-identical"):
        identity.verify(tmp_path, revision, pre_caption=True)
    stage("1440p", baselines["1440p"])
    stage("2160p", baselines["2160p"], exported=b"not embedded")
    with pytest.raises(ValueError, match="ordinary package or receipt"):
        identity.verify(tmp_path, revision, pre_caption=True)
    stage("2160p", baselines["2160p"], recorded_revision="b" * 40)
    with pytest.raises(ValueError, match="ordinary package or receipt"):
        identity.verify(tmp_path, revision, pre_caption=True)


def test_uhd_production_projection_keeps_every_other_shader_and_operation(monkeypatch):
    blobs = {i: bytes([i]) for i in range(1, 229)}
    stack = {i: identity.digest(blobs[i]) for i in (71, 92, 148, 169)}
    assert set(identity.MEASURED) == set(stack)
    package = SimpleNamespace(audio_song=b"B", frame=[{"op": "dispatch", "shader": 71}],
                              shaders=[SimpleNamespace(shader_id=i, blob=blob, entry_point="CSMain")
                                       for i, blob in blobs.items()])
    def summary():
        return {"capability": {"compiler_fingerprint": "a", "profile_fingerprint": "b"},
                "frame": deepcopy(package.frame), "score": identity.digest(package.audio_song),
                "shaders": [{"shader_id": s.shader_id, "entry_point": s.entry_point,
                             "blob_sha256": identity.digest(s.blob), "blob_size": len(s.blob)}
                            for s in package.shaders]}
    package.to_dict = summary
    monkeypatch.setattr(identity.cube.nwp_package, "decode_package", lambda _: package)
    monkeypatch.setattr(identity, "MEASURED", stack)
    monkeypatch.setattr(identity, "BASE_SCORE", identity.digest(package.audio_song))
    monkeypatch.setattr(identity, "BASELINE_PROJECTION", identity.unchanged_projection(package, stack))
    assert identity.verify_uhd(b"encoded") == stack
    selected = package.shaders[70]
    selected.blob = b"wrong claimed replacement"
    with pytest.raises(ValueError, match="exact four"):
        identity.verify_uhd(b"encoded")
    selected.blob = blobs[71]
    untouched = package.shaders[126]
    untouched.blob = b"wrong c_break shader"
    with pytest.raises(ValueError, match="outside four shaders"):
        identity.verify_uhd(b"encoded")
    untouched.blob = blobs[127]
    package.frame[0]["shader"] = 92
    with pytest.raises(ValueError, match="outside four shaders"):
        identity.verify_uhd(b"encoded")
    package.frame[0]["shader"] = 71
    package.audio_song = b"wrong score"
    with pytest.raises(ValueError, match="accepted B score"):
        identity.verify_uhd(b"encoded")


def test_production_identity_gate_precedes_uploads_and_legacy_modes_are_immutable():
    ci = (ROOT / ".github/workflows/ci.yml").read_text()
    link = ci.index("Link the three whole-film players with one shared build")
    gate = ci.index("Verify linked NW-21 production players against qualified UHD and unchanged controls")
    assert link < gate < ci.index("Seal 1080p Cube payload")
    assert f"github.event.pull_request.head.sha != '{identity.BASELINE_HEAD}'" in ci[gate:ci.index("Seal 1080p Cube payload")]
    for marker in ("Stage NW-21 ordinary UHD playback capture", "Validate and stage the one optional NW-21 six-cue"):
        start = ci.index(marker)
        end = ci.index("retention-days: 7", start)
        assert ci[start:end].count(f"github.event.pull_request.head.sha == '{identity.BASELINE_HEAD}'") == 2


@pytest.mark.parametrize("profile,margin", (("1080p",59),("1440p",79),("2160p",118)))
def test_caption_export_contains_exact_atlas_and_native_mirrored_margin(profile, margin):
    import nw03_compiler as compiler
    import nw20_composition as composition
    import nw20_whole_film as whole

    film = composition.read(compiler.load_graph(ROOT / composition.GRAPH))
    extent = whole.RENDER_PROFILES[profile]
    left, remake = film.titles[-2:]
    assert remake.text == "4K RTX Remake (2026)"
    assert (left.start, left.end, left.fade_in, left.fade_out) == (9_956_594,10_285_737,.1,.9)
    assert (remake.start, remake.end, remake.fade_in, remake.fade_out) == (left.start, left.end, left.fade_in, left.fade_out)
    assert set("4KTX()206") <= set(remake.glyphs["glyphs"])
    left_ink, right_ink = (
        composition.ink_bounds(*composition.title_output_pixels(title, extent))
        for title in (left, remake)
    )
    assert left_ink[0] == extent[0] - right_ink[2] == margin
    assert left_ink[1] == right_ink[1] and left_ink[2] <= right_ink[0]
    assert identity.digest(whole.overlay_atlas(film, extent)) == identity.CAPTION_ATLAS[profile]


def test_caption_identity_rejects_atlas_only_or_any_unrelated_change(monkeypatch):
    atlas = b"the complete approved atlas"
    package = SimpleNamespace(
        audio_song=b"B",
        resources=[{"resource_id":8, "size_bytes":len(atlas), "binding_slot":0}],
        frame=[{"op":"dispatch", "shader":83}],
        parameters=[SimpleNamespace(parameter_id=8, name="nw.buffer.init.8", type="film_overlay_v1", value=atlas)],
        shaders=[{"shader_id":83,"blob_size":5,"blob_sha256":"exact QHD AO"}],
    )
    def summary():
        value = package.parameters[0].value
        return {"capability":{"compiler_fingerprint":"a", "profile_fingerprint":"b"},
                "resources":deepcopy(package.resources), "frame":deepcopy(package.frame),
                "parameters":[{"parameter_id":8, "name":"nw.buffer.init.8", "type":"film_overlay_v1",
                               "component_count":len(value)//4, "value_bytes":len(value),
                               "value_sha256":identity.digest(value)}],
                "shaders":deepcopy(package.shaders)}
    package.to_dict = summary
    monkeypatch.setattr(identity.cube.nwp_package, "decode_package", lambda _: package)
    monkeypatch.setattr(identity, "BASE_SCORE", identity.digest(package.audio_song))
    monkeypatch.setattr(identity, "CAPTION_ATLAS", {"1440p":identity.digest(atlas)})
    monkeypatch.setattr(identity, "PRE_CAPTION_WITHOUT_ATLAS", {"1440p":identity.without_atlas(package, {})})
    assert identity.verify_captioned("1440p", b"encoded") == {}
    package.parameters[0].value = b"altered atlas"
    with pytest.raises(ValueError, match="exact approved titles"):
        identity.verify_captioned("1440p", b"encoded")
    package.parameters[0].value = atlas
    package.shaders[0]["blob_sha256"] = "different QHD AO"
    with pytest.raises(ValueError, match="outside the exact title and shader scope"):
        identity.verify_captioned("1440p", b"encoded")


def test_captioned_uhd_requires_old_and_new_slots_and_pins_all_remaining_bytes(monkeypatch):
    promotion=identity.whole_rtx
    blobs={i:bytes([i]) for i in range(1,229)}
    entries={i:entry for i,(entry,_) in promotion.QUALIFIED.items()}
    previous={i:identity.digest(blobs[i]) for i in identity.MEASURED}
    current={i:(entry,identity.digest(blobs[i])) for i,entry in entries.items()}
    atlas=b"the exact approved UHD atlas"
    package=SimpleNamespace(
        audio_song=b"B",
        shaders=[SimpleNamespace(shader_id=i,entry_point=entries.get(i,"CSMain"),blob=data)
                 for i,data in blobs.items()],
        parameters=[SimpleNamespace(parameter_id=8,name="nw.buffer.init.8",type="film_overlay_v1",value=atlas)],
        frame=[{"op":"present","resource":2}],
    )
    def summary():
        return {"capability":{"compiler_fingerprint":"a","profile_fingerprint":"b"},
                "frame":deepcopy(package.frame),
                "shaders":[{"shader_id":s.shader_id,"entry_point":s.entry_point,
                            "blob_sha256":identity.digest(s.blob),"blob_size":len(s.blob)}
                           for s in package.shaders]}
    package.to_dict=summary
    monkeypatch.setattr(identity.cube.nwp_package,"decode_package",lambda _:package)
    monkeypatch.setattr(identity,"MEASURED",previous)
    monkeypatch.setattr(identity,"CAPTION_ATLAS",{"2160p":identity.digest(atlas)})
    monkeypatch.setattr(identity,"BASE_SCORE",identity.digest(package.audio_song))
    monkeypatch.setattr(promotion,"QUALIFIED",current)
    monkeypatch.setattr(promotion,"UNCHANGED_PROJECTION",identity.unchanged_projection(package,current))
    monkeypatch.setattr(promotion,"PROMOTED_NWP",identity.digest(b"sealed"))
    assert identity.verify_captioned("2160p",b"sealed")=={**previous,**{i:s for i,(_,s) in current.items()}}

    for slot, message in ((71,"exact four"),(85,"exact 17"),(128,"exact 17"),
                          (127,"outside the 17"),(183,"outside the 17")):
        package.shaders[slot-1].blob=b"not licensed by this qualification"
        with pytest.raises(ValueError,match=message):
            identity.verify_captioned("2160p",b"sealed")
        package.shaders[slot-1].blob=blobs[slot]
    package.shaders[84].entry_point="CSMain"
    with pytest.raises(ValueError,match="exact 17"):
        identity.verify_captioned("2160p",b"sealed")
    package.shaders[84].entry_point=entries[85]
    package.frame[0]["resource"]=7
    with pytest.raises(ValueError,match="outside the 17"):
        identity.verify_captioned("2160p",b"sealed")
    package.frame[0]["resource"]=2
    with pytest.raises(ValueError,match="exact promoted Windows package"):
        identity.verify_captioned("2160p",b"resealed with different bytes")
