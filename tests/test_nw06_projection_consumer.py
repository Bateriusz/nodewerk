"""Neutral editable projection consumer; portable source/package evidence only."""

from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import nw03_compiler as compiler
import nw05_export as export
import nw06_export as raster_export
import nw06_raster as raster
import nw06_raster_projection as projection
import nw08_editor as editor
import nw20_composition as composition
import nw20_whole_film as whole
import nwp_package as nwp

FIXTURE = ROOT / "fixtures/whole_film/projection-translation"
MATERIAL = "marker_material"


def descriptor(document):
    return json.loads(document.nodes[MATERIAL].params[projection.FIELD][0])


def tracked_vertex(leaf):
    return next(role.generated for role in leaf.shaders
                if role.generated.entry_point == "RasterVS"
                and "ProjectionTranslationX" in role.generated.hlsl)


def test_neutral_source_has_independent_authored_controls_and_asymmetric_texture():
    source = compiler.load_graph(FIXTURE / "neutral.nwgraph")
    assert compiler.validate_graph_document(source) == []
    scene = raster.read(source)
    track = scene.passes[1][projection.FIELD]
    assert (scene.width, scene.height, scene.duration) == (1920, 1080, 40000)
    assert (track.clock.numerator, track.clock.denominator, track.clock.samples_per_beat) == (3, 2, 30000)
    assert (track.start_q16, track.end_q16) == (-8192, 24576)
    assert track.windows == (projection.Window(0, 40000, 0, 0, 131072),)
    assert scene.passes[1]["uv_translation"] == (.375, .5, 0)
    assert scene.camera["euler_radians"] == (0, 0, 0)
    assert scene.stages == (dict(scale=(1, 1, 1), rotation_turns=(0, 0, 0), translation=(0, 0, 0)),)
    assert not scene.layers and len(scene.passes) == 2
    assert all(layer["type"] == "glow_rect" for texture in scene.textures for layer in texture["layers"])

    # These three texels follow separately from the eight-wide authored stripe.
    # At full coverage the existing separately truncated Fade64 emits 192 red.
    sys.path.insert(0, str(ROOT / "tools/ci"))
    import bunt_raster_reference as reference
    image = scene.textures[1]
    assert [reference.texture_pixel(image, x, 4)[:3] for x in (0, 3, 7)] == [
        (0, 0, 96), (192, 0, 0), (0, 0, 96)]
    code = tracked_vertex(raster.lower_program(source)).hlsl
    assert "(master/2u)*3u+((master%2u)*3u)/2u" in code
    assert "return asfloat(0x3ec00000u);" in code
    assert all(token not in code for token in ("20045u", "147u", "32750", "100097"))


def test_neutral_studio_endpoint_clock_edits_direct_linked_exports_and_restoration(tmp_path, monkeypatch):
    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST", raising=False)
    digest = compiler._ensure_nw02_digest_binary()
    if digest is None and compiler._nw02_digest_compiler() is None:
        pytest.skip("real editable roundtrip needs the C++20 NW02 source verifier")
    assert digest is not None
    source = tmp_path / "source"
    source.mkdir()
    for name in ("neutral.nwgraph", "neutral-film.nwgraph", "neutral-clock.song.json"):
        shutil.copyfile(FIXTURE / name, source / name)
    child_path, parent_path = source / "neutral.nwgraph", source / "neutral-film.nwgraph"
    original_parent = parent_path.read_bytes()
    template = tmp_path / "template.exe"
    template.write_bytes(b"MZ" + bytes(256))

    # Ordinary direct export already exposes its explicit test-container option.
    # Linked export uses the normal exporter with only offline DXC substituted;
    # the unpinned version keeps every resulting package nonrelease.
    monkeypatch.setattr(compiler, "resolve_dxc", lambda _: Path(__file__))
    monkeypatch.setattr(compiler, "query_dxc_version", lambda _: "portable projection fixture")
    monkeypatch.setattr(compiler, "compile_generated_shader", lambda shader, *args, **kwargs: {
        "blob": raster_export._test_dxil_container({"cs_6_0": 5, "vs_6_0": 1, "ps_6_0": 0}[shader.target])})

    with compiler._verified_nw02_executable(digest.resolve(), digest.parent.resolve()):
        session = editor.GraphEditorSession.open(child_path)
        original = descriptor(session.document)
        endpoint = deepcopy(original)
        endpoint["end_q16"] = 139264
        clock = deepcopy(original)
        clock["clock"] = {"numerator": 1, "denominator": 1, "samples_per_beat": 10000}
        clock["windows"][0]["local_end"] = 20000
        observed = []
        for name, authored in (("baseline", original), ("endpoint", endpoint),
                               ("clock", clock), ("restored", original)):
            assert session.set_parameter(MATERIAL, projection.FIELD, [json.dumps(authored)]).valid
            session.save(child_path)
            reopened = editor.GraphEditorSession.open(child_path)
            assert reopened.semantic_digest_canonical and descriptor(reopened.document) == authored
            leaf = raster.lower_program(reopened.document)
            direct = reopened.export(tmp_path / (name + "-direct"),
                settings=export.ExportSettings(byte_ceiling=None, player_template=str(template)),
                allow_test_payloads=True).artifacts[nwp.COMMON_PROFILE_ID]
            assert direct.package.flags == 0
            assert nwp.decode_package(direct.package_bytes, allow_dev=True) == direct.package

            parent = editor.GraphEditorSession.open(parent_path)
            film = composition.read(parent.document)
            linked = parent.export(tmp_path / (name + "-linked"),
                settings=export.ExportSettings(byte_ceiling=None), allow_unpinned_dxc=True,
                cache_dir=tmp_path / (name + "-cache"))
            linked_bytes = (Path(linked.output_directory) / "film.nwp").read_bytes()
            package = nwp.decode_package(linked_bytes, allow_dev=True)
            assert package.flags == nwp.AUDIO_EXTENSION_FLAG
            assert (film.end, film.score_end, film.titles, film.credit) == (40000, 40000, (), None)
            assert [(clip.start, clip.end, clip.local_start) for clip in film.clips] == [(0, 40000, 0)]
            assert film.clips[0].graph.encode() == child_path.read_bytes()
            assert package.audio_song == film.score
            assert [(op.opcode, tuple(a.value for a in op.operands)) for op in package.frame
                    if op.opcode == "frame.select_cue"] == [("frame.select_cue", (0, 40000, 0))]
            linked_roles = whole.lower_program(parent.document, film, whole.overlay_atlas(film), (1920, 1080))[5]
            # Linking retains the tracked material vertex source exactly.
            assert [role.hlsl for role in linked_roles if "ProjectionTranslationX" in role.hlsl] == [tracked_vertex(leaf).hlsl]
            observed.append((reopened.semantic_digest, direct.package_bytes, linked_bytes,
                             tuple(role.generated for role in leaf.shaders), sha256(film.score).hexdigest()))

        assert observed[0] == observed[3]
        assert len({row[0] for row in observed[:3]}) == 3
        assert len({row[1] for row in observed[:3]}) == 3
        assert len({row[2] for row in observed[:3]}) == 3
        assert len({row[4] for row in observed}) == 1
        for changed in observed[1:3]:
            assert [(before.entry_point, before.target) for before, after in zip(observed[0][3], changed[3], strict=True)
                    if before != after] == [("RasterVS", "vs_6_0")]
    assert parent_path.read_bytes() == original_parent
