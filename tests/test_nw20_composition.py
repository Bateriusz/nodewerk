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
