"""Typed graph composition, authoring transactions, and lowering contracts."""
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import nw03_compiler as compiler
import audio_song
import nw08_editor as editor
import nw13_audio
import nw20_composition as composition
import nw20_film_assembly as reference


def _read(path):
    return composition.read(compiler.load_graph(path))


def _write_json(path, value):
    path.write_text(json.dumps(value) + "\n", encoding="utf-8", newline="\n")


def make_two_clips(folder):
    """Use actual authored scenes and a short independently compiled test song."""
    folder.mkdir(parents=True,exist_ok=True)
    production=ROOT/"productions/nw20"
    for stem in ("c_pre_b","c_pre_c"):
        for kind in ("geometry","scene","production"):
            name=f"{stem}.{kind}.json"
            shutil.copyfile(production/name, folder/name)
    shutil.copyfile(production/"title-layers.json", folder/"title-layers.json")
    song=json.loads((production/"c_pre_b.song.json").read_bytes())
    song["duration_ticks"]=12000
    song["tracks"][0]["notes"]=song["tracks"][0]["notes"][:1]
    song["tracks"][0]["notes"][0]["duration"]=11000
    _write_json(folder/"scratch.song.json", song)
    digest=sha256(nw13_audio.compile_to_nwas(song)).hexdigest()
    keep={"clock","clip_start","clip_3","clip_4","title_start","title_0","score","coda","compose"}
    doc=compiler.load_graph(ROOT/composition.GRAPH)
    doc.nodes["coda"]=replace(doc.nodes["clock"],node_id="coda",operator_id="nw.film.coda",
                               params={"duration":["96000"],"text":["Legacy credit"]},inputs={})
    doc.nodes={key:node for key,node in doc.nodes.items() if key in keep}
    doc.layout={key:xy for key,xy in doc.layout.items() if key in keep}
    doc.nodes["clip_3"].inputs["previous"]=("clip_start","out")
    for clip in ("clip_3","clip_4"):
        doc.nodes[clip].params["duration"]=["6000"]
    doc.nodes["title_0"].params.update(begin=["300"],end=["9000"])
    doc.nodes["score"].params.update(source=["scratch.song.json"],sha256=[digest])
    doc.nodes["compose"].inputs.update(clips=("clip_4","out"),titles=("title_0","out"),coda=("coda","out"))
    path=folder/"test.nwgraph"
    path.write_text(editor.emit_graph_text(doc),encoding="utf-8",newline="\n")
    return path


def apply_edits(session):
    for key,param,value in [("clip_3","duration",5700),("clip_4","duration",6300),
                            ("clip_4","local_start",475),("title_0","begin",350),
                            ("title_0","fade_in",.2),("coda","text","Scratch edit"),
                            ("coda","duration",80500)]:
        assert session.set_parameter(key,param,value).valid, (key,param,value)


def test_cube_composition_matches_locked_clock_and_score():
    current=_read(ROOT/composition.GRAPH)
    locked=reference.load(ROOT)
    assert current.digest.startswith("sha256:v1:")
    assert [(c.label,c.start,c.end,c.local_start,sha256(c.graph.encode()).hexdigest()) for c in current.clips] == [
        (c.id,c.frame_begin,c.frame_end,0,c.graph_sha256) for c in locked.cues]
    assert [(t.asset["id"],t.start,t.end,t.fade_in,t.fade_out) for t in current.titles[:-1]] == [
        (x.id,x.frame_begin,x.frame_end,.1,.9) for x in locked.overlays]
    assert tuple(t.asset for t in current.titles[:-1])==locked.title_layers
    base, mirrored=current.titles[-2:]
    assert base.asset["id"]=="c_txt_cr5" and mirrored.text=="4K RTX Remake (2026)"
    assert (mirrored.start,mirrored.end,mirrored.fade_in,mirrored.fade_out)==(base.start,base.end,base.fade_in,base.fade_out)
    assert sha256(locked.score).hexdigest()==reference.SCORE_SHA # original A remains reproducible
    assert audio_song.decode_song(current.score)=={"version":4,"duration_ticks":10368023,
        "oscillator_peak":29,"noise_bands":7,"peak_voices":43}
    assert sha256(current.score[16:]).hexdigest()=="270c718729cad9ebb0d2d5a438615f4d6f2f63deef694c41404727b25c756c8a"
    assert current.credit is None and current.score_end==current.end==10368023


def test_studio_edit_save_reopen_moves_tracks_not_score(tmp_path):
    path=make_two_clips(tmp_path/"project")
    original=_read(path)
    assert [(c.start,c.end,c.local_start) for c in original.clips]==[(0,6000,0),(6000,12000,0)]
    session=editor.GraphEditorSession.open(path)
    apply_edits(session)
    path=session.save(path.with_name("edited.nwgraph"))
    reopened=editor.GraphEditorSession.open(path)
    changed=_read(path)
    assert reopened.semantic_digest==changed.digest and changed.digest!=original.digest
    assert reopened.timeline_duration()==92500
    assert [(c.start,c.end,c.local_start) for c in changed.clips]==[(0,5700,0),(5700,12000,475)]
    assert (changed.titles[0].start,changed.titles[0].end,changed.titles[0].fade_in)==(350,9000,.2)
    assert (changed.credit,changed.end)==("Scratch edit",92500)
    assert changed.score==original.score and [c.graph for c in changed.clips]==[c.graph for c in original.clips]
    title=changed.titles[0]
    rect,mask=composition.title_pixels(title.asset)
    assert mask==composition.title_pixels(original.titles[0].asset)[1]
    assert rect == (58,703,768,192) and len(mask)==768*192
    reopened.save(path)
    assert _read(path)==changed


def test_composition_rejects_wrong_score_and_unconfined_assets(tmp_path):
    path=make_two_clips(tmp_path/"project")
    session=editor.GraphEditorSession.open(path)
    assert session.set_parameter("score","sha256","0"*64).valid
    session.save(path)
    with pytest.raises(ValueError,match="content identity"):
        _read(path)
    assert session.set_parameter("clip_3","production","../c_pre_b.production.json").valid
    session.save(path)
    with pytest.raises(ValueError,match="unsafe composition source"):
        _read(path)


def test_composition_rejects_overlong_clip_or_cross_lane_connection(tmp_path):
    path=make_two_clips(tmp_path/"project")
    session=editor.GraphEditorSession.open(path)
    assert session.set_parameter("clip_3","local_start",999999).valid
    session.save(path)
    with pytest.raises(ValueError,match="clip window exceeds"):
        _read(path)
    path.write_text(path.read_text().replace("input clips clip_4.out","input clips title_0.out"),encoding="utf-8")
    with pytest.raises(compiler.CompilerError):
        compiler.load_graph(path)


def test_studio_and_cli_export_receive_the_same_edited_whole_graph(tmp_path, monkeypatch):
    """Export seam only; native DXC/package production is tested separately."""
    from contextlib import redirect_stdout
    from io import StringIO

    import nodewerkc
    import nw08_gui
    import nw08_studio
    import nw20_whole_film

    project=make_two_clips(tmp_path/"project")
    unchanged=project.read_bytes()
    calls=[]
    def record_export(document,output_directory,**opts):
        # Record the actual document handed off by each frontend. No DXIL or
        # runnable package is claimed by this explicit seam double.
        film=composition.read(document)
        calls.append((film,opts))
        directory=Path(output_directory)
        directory.mkdir(parents=True,exist_ok=True)
        payload=("front-end-seam-only:"+film.digest).encode()
        (directory/"film.nwp").write_bytes(payload)
        return {"ok":True,"format":"nwgraph.film-composition-export",
                "delivery_state":"whole-film-package","package_file":"film.nwp","package_bytes":len(payload),
                "package_sha256":sha256(payload).hexdigest(),"executable_bytes":0,
                "clip_count":len(film.clips),"title_count":len(film.titles)}
    monkeypatch.setattr(nw20_whole_film,"export",record_export)
    application=nw08_studio.StudioApplication.create(project,player_template="unrelated-preview-template")
    try:
        # The GUI uses these actions for inspector edits and its Export button.
        actions=nw08_gui.GuiActions(application)
        # A window opened first on a 960k-tick proof must adopt this graph's
        # exact sample range on File/Open and after clip/coda edits.
        from types import SimpleNamespace
        scale={"to":960000,"resolution":800,"value":0}
        window=SimpleNamespace(application=application,timeline=SimpleNamespace(
            cget=scale.get,configure=scale.update,get=lambda:scale["value"],
            set=lambda tick:scale.update(value=tick)))
        nw08_gui.StudioWindow._sync_timeline_extent(window)
        assert scale=={"to":107999,"resolution":1,"value":0}
        assert application.session.timeline_duration()==108000
        actions.scrub(108000)
        apply_edits(actions)
        nw08_gui.StudioWindow._sync_timeline_extent(window)
        assert scale=={"to":92499,"resolution":1,"value":92499}
        assert application.session.timeline_duration()==92500
        observed=actions.export_to(tmp_path/"gui")
        assert observed["delivery_state"]=="whole-film-package"
        assert project.read_bytes()==unchanged  # export includes unsaved changes
        saved=application.session.save(project.with_name("edited.nwgraph"))
    finally:
        application.close()
    requested=tmp_path/"delivered.nwp"
    # The in-process command must resolve stdout at each invocation rather
    # than writing to whatever capture stream was active at module import.
    output=StringIO()
    with redirect_stdout(output):
        assert nodewerkc.main(["export",str(saved),str(requested)])==0
    assert json.loads(output.getvalue())["report"]["delivery_state"]=="whole-film-package"
    assert requested.read_bytes()==(tmp_path/"gui/film.nwp").read_bytes()
    assert len(calls)==2 and calls[0][0]==calls[1][0]
    film=calls[0][0]
    assert [(clip.start,clip.end,clip.local_start) for clip in film.clips]==[
        (0,5700,0),(5700,12000,475)]
    assert film.end==92500 and film.credit=="Scratch edit"
    assert len(film.titles)==1 and film.titles[0].start==350
    assert nodewerkc.main(["export",str(saved),str(tmp_path/"invalid.exe"),
                            "--link-manifest",str(tmp_path/"wrong-single-scene.json")])==1
    assert len(calls)==2
    # Lower-level .nwp compilation shares the same whole-program seam too;
    # neither calls an individual scene target. Its real DXC/decoder proof is
    # independent of these explicit front-end fixture bytes.
    compiled=tmp_path/"compiled.nwp"
    compiler.compile_package(saved,compiled)
    assert len(calls)==3 and calls[-1][0]==film and compiled.read_bytes()==requested.read_bytes()
    with pytest.raises(compiler.CompilerError, match="overrides"):
        compiler.compile_package(saved,compiled,shader_thread_group=(8,8,1))
    assert len(calls)==3 and compiled.read_bytes()==requested.read_bytes()


LINKED_FILM = ROOT / "fixtures/nw08/linked-film"


def test_linked_studio_graph_save_changes_preview_and_native_scene(tmp_path, monkeypatch):
    """Use real graph/Studio/NFS1/NWP paths; substitute DXC, never the scene or package."""
    import nodewerkc
    import film_scene_table as wire
    import nw04_fixture
    import nw08_preview as preview
    import nwp_package

    project = tmp_path / "source"
    shutil.copytree(LINKED_FILM, project)
    source = project / "sequence.nwgraph"
    original_parent = source.read_bytes()
    parent = editor.GraphEditorSession.open(source)
    child_path = project / "lens.nwgraph"
    child = editor.GraphEditorSession.open(child_path)
    previous = child.semantic_digest
    scene = json.loads(child.node("film").params["scene"][0])

    # The adjacent historical import recipe is not a fallback or a second
    # authority. Even this malformed file is never consumed by graph mode.
    (project / "lens.production.json").write_text("not a production", encoding="utf-8")
    exe = tmp_path / "fixture.exe"
    exe.write_bytes(b"MZ")
    monkeypatch.setattr(compiler, "resolve_dxc", lambda _: exe)
    monkeypatch.setattr(compiler, "query_dxc_version", lambda _: compiler.load_pinned_dxc_version(ROOT))
    monkeypatch.setattr(compiler, "compile_generated_shader",
                        lambda *a, **k: {"blob": nw04_fixture.make_dxil_container()})

    def package(path, expected_fov):
        raw = path.read_bytes()
        model = nwp_package.decode_package(raw)
        blob, = (p.value for p in model.parameters if p.type == "film_scene_v1")
        assert wire.validate(blob)
        # NFS1 header field 20 is the shot table offset; shot field 13
        # contains the float32 vertical FOV consumed by the shader.
        assert wire.SHOT.unpack_from(blob, wire.HEADER.unpack_from(blob)[20])[13] == expected_fov
        cues = [tuple(o.value for o in cmd.operands) for cmd in model.frame
                if cmd.opcode == "frame.select_cue"]
        assert cues == [(0, 12000, 0)]
        assert sha256(model.audio_song).hexdigest() == "18691151722d31857e8b1c8d68fec9622396339a4ac87667291b182be83a769d"
        return raw, blob

    backend = preview.WindowsRuntimePreviewBackend(exe)
    try:
        def preview_bundle():
            return backend._ensure_bundle(parent.document, width=1920, height=1080)[:2]

        key, before = preview_bundle()
        first, old_table = package(before.package_path, 47)
        assert before.sources_match(parent.document)
        assert {d.name for d in before.composition_sources} == {"lens.nwgraph", "tone.song.json"}
        scene["cameras"][0]["shots"][0]["projection"]["fov_degrees"] = 39
        edit = child.set_parameter("film", "scene", [json.dumps(scene, separators=(",", ":"), sort_keys=True)])
        assert edit.valid and edit.semantic_digest != previous
        assert before.sources_match(parent.document)  # unsaved changes in another document are not visible
        child.save(child_path)
        reopened = editor.GraphEditorSession.open(child_path)
        assert reopened.semantic_digest == edit.semantic_digest
        assert not before.sources_match(parent.document) and source.read_bytes() == original_parent
        key2, after = preview_bundle()
        assert key2 != key and after.sources_match(parent.document)
        second, new_table = package(after.package_path, 39)
        assert second != first and new_table != old_table
        assert preview_bundle()[1] is after
        film = composition.read(parent.document)
        assert film.clips[0].sources == {"graph": sha256(child_path.read_bytes()).hexdigest()}
        assert film.score_end == film.end == 12000
        reopened.save(child_path)
        assert after.sources_match(parent.document)
        for name in ("delivered.nwp", "repeated.nwp"):
            delivery = tmp_path / name
            assert nodewerkc.main(["export", str(source), str(delivery)]) == 0
            assert package(delivery, 39) == (second, new_table)
    finally:
        backend.close()


def test_linked_film_rejects_missing_invalid_recursive_and_unconfined_children(tmp_path):
    project = tmp_path / "source"
    shutil.copytree(LINKED_FILM, project)
    source, child = project / "sequence.nwgraph", project / "lens.nwgraph"
    parent = compiler.load_graph(source)
    for name in ("../lens.nwgraph", "/lens.nwgraph", "nul.nwgraph"):
        parent.nodes["shot"].params["production"] = [name]
        with pytest.raises(ValueError, match="unsafe composition source"):
            composition.read(parent)

    child_text = child.read_text(encoding="utf-8")
    child.unlink()
    (project / "lens.production.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="missing or linked composition source: lens.nwgraph"):
        _read(source)
    for content, diagnostic in [(b"\xff", "invalid linked film graph lens.nwgraph"),
                                (b"???", "invalid linked film graph lens.nwgraph"),
                                (source.read_bytes(), "nested film compositions"),
                                ((child_text + "\nnode unused nw.geom.sphere@1.0.0 frequency=initialization residency=logical\n  param radius 3\n").encode(),
                                 "outside the presented film")]:
        child.write_bytes(content)
        with pytest.raises(ValueError, match=diagnostic):
            _read(source)
    # Production manifests retain the established JSON reader's encoding and
    # semantic diagnostics; catalog reservation must not impose graph UTF-8.
    parent.nodes["shot"].params["production"] = ["lens.production.json"]
    for content, error, diagnostic in [(b"\xff", UnicodeDecodeError, "utf-8"),
                                       ("{}".encode("utf-16"), ValueError, "invalid production identity: lens.production.json")]:
        (project / "lens.production.json").write_bytes(content)
        with pytest.raises(error, match=diagnostic):
            composition.read(parent)
    # A legitimate Studio document may still be inadmissible for this parent.
    child.write_text(child_text.replace("1920", "1280"), encoding="utf-8")
    with pytest.raises(ValueError, match="authored canvas"):
        _read(source)
    parent.nodes["shot"].params["production"] = ["sequence.nwgraph"]
    with pytest.raises(ValueError, match="nested film compositions"):
        composition.read(parent)
