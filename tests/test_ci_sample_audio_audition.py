"""Portable sample-audition routing, exact-source and lossless handoff negatives."""
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import wave

MODULE = Path(__file__).resolve().parents[1] / "tools/ci/sample_audio_audition.py"
spec = importlib.util.spec_from_file_location("sample_audio_audition", MODULE)
audio = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audio)


def reject(call):
    try:
        call()
    except ValueError:
        return
    raise AssertionError("invalid input accepted")


def test_audition_routes_only_changed_tracks_and_shared_dependencies():
    tracks = {"nw24", "nw25"}
    assert audio.select(["productions/nw25/gargantua.song.json"], tracks) == ["nw25"]
    assert audio.select(["productions/nw25/README.md", "src/audio/nwas_wire.h"], tracks) == sorted(tracks)
    reject(lambda: audio.select(["productions/nw26/README.md"], tracks))
    reject(lambda: audio.select(["docs/irrelevant.md"], tracks))


def test_audition_requires_main_same_repository_and_exact_parents(monkeypatch, tmp_path):
    import subprocess

    def git(*args):
        return subprocess.check_output(["git", "-C", str(tmp_path), *args]).decode().strip()

    git("init", "-q")
    git("config", "user.name", "Test")
    git("config", "user.email", "test@example.invalid")
    folder = tmp_path / "productions/nw24"
    folder.mkdir(parents=True)
    (folder / "audition.v1.json").write_text("{}")
    git("add", "--", "productions/nw24/audition.v1.json")
    empty = git("mktree")
    tree = git("write-tree")

    def commit(tr, message, *parents):
        return git("commit-tree", tr, "-m", message, *[x for p in parents for x in ("-p",p)])

    older = commit(empty, "advertised old main")
    side = commit(empty, "merged side parent", older)
    base = commit(empty, "actual main", older, side)
    current = commit(empty, "main has advanced again", base)
    head = commit(tree, "exact PR head", older)
    merge = commit(tree, "trusted synthetic merge", base, head)
    git("update-ref", "refs/remotes/origin/main", current)
    git("checkout", "--detach", head)
    event = {"repository":{"full_name":"source/r"}, "pull_request":{
        "base":{"ref":"main","sha":base,"repo":{"full_name":"source/r"}},
        "head":{"sha":head,"repo":{"full_name":"source/r"}}}}
    monkeypatch.setattr(audio, "ROOT", tmp_path)

    assert audio.expected_plan(event, merge)["tracks"] == ["nw24"]
    event["pull_request"]["base"]["sha"] = older
    plan = audio.expected_plan(event, merge)
    assert (plan["tracks"], plan["base"], plan["event_base"], plan["head"], plan["merge"], plan["tree"]) == (
        ["nw24"], base, older, head, merge, tree)

    # A side parent is an ancestor of main but not on the target's first-parent
    # history. An advertised base that is ahead or unrelated also cannot pass.
    reject(lambda: audio.expected_plan(event, commit(tree, "wrong base", side, head)))
    reject(lambda: audio.expected_plan(event, commit(tree, "wrong head", base, side)))
    reject(lambda: audio.expected_plan(event, commit(tree, "reversed", head, base)))
    reject(lambda: audio.expected_plan(event, commit(tree, "three parents", base, head, older)))
    for wrong_base in (current, side, commit(empty, "unrelated")):
        event["pull_request"]["base"]["sha"] = wrong_base
        reject(lambda: audio.expected_plan(event, merge))
    event["pull_request"]["base"]["sha"] = older
    git("checkout", "--detach", base)
    reject(lambda: audio.expected_plan(event, merge))
    event["pull_request"]["head"]["repo"]["full_name"] = "fork/r"
    reject(lambda: audio.expected_plan(event, merge))


def test_audition_pcm_and_frame_plan_verify_data_not_just_header():
    with tempfile.TemporaryDirectory() as td:
        folder = Path(td)
        pc = bytes(4 * 1200)
        expected = {"frames":1200,"pcm_sha256":hashlib.sha256(pc).hexdigest()}
        name = folder / "test.wav"
        with wave.open(str(name), "wb") as w:
            w.setparams((2,2,48000,0,"NONE","not compressed"))
            w.writeframes(pc)
        audio.verify_wav(name, expected)
        reject(lambda: audio.verify_wav(name, {**expected,"frames":1199}))
        name.write_bytes(name.read_bytes()[:-1] + b"\x01")
        reject(lambda: audio.verify_wav(name, expected))
        csv = folder / "plan.csv"
        csv.write_text("frame,tick,sample\n0,0,0\n1,800,800\n")
        audio.verify_plan(csv, 1200)
        csv.write_text("frame,tick,sample\n0,0,0\n1,800,801\n")
        reject(lambda: audio.verify_plan(csv, 1200))


def test_audition_no_unbounded_manifest_path_and_exact_registered_ids(tmp_path):
    for track in audio.TRACKS:
        folder = audio.ROOT / "productions" / track
        if not folder.exists():
            continue
        config = audio.read_contract(folder)
        corrupted = {**config, "manifest":"../secret.song.json"}
        (tmp_path / "audition.v1.json").write_text(json.dumps(corrupted))
        reject(lambda: audio.read_contract(tmp_path))
        inventory = json.loads((audio.ROOT / "ci/production-targets.v1.json").read_bytes())
        assert f"productions/{track}/audition.v1.json" in inventory["reference_sources"]


def test_audition_stock_byte_pins_survive_autocrlf_and_reject_real_edit(tmp_path):
    import subprocess
    import sys
    import shutil
    fixture = tmp_path / "source"
    fixture.mkdir()
    def git(cwd,*args):
        return subprocess.check_output(["git","-C",str(cwd),*args],stderr=subprocess.STDOUT)
    paths = [".gitattributes","tools/nw20/sopho_trajectory.py","tools/audio_trajectory.py",
             "productions/nw24/build_score.py"]
    for path in paths:
        dst = fixture / path
        dst.parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(audio.ROOT/path,dst)
    git(fixture,"init","-q")
    git(fixture,"add","--",*paths)
    git(fixture,"-c","user.name=Test","-c","user.email=test@example.invalid","commit","-qm","fixture")
    work=tmp_path / "autocrlf"
    git(tmp_path,"-c","core.autocrlf=true","clone","--quiet",str(fixture),str(work))
    check = [sys.executable,"-c",
             "import sys;from pathlib import Path as P;sys.path.insert(0,'productions/nw24');"
             "from build_score import modules;modules(P.cwd())"]
    subprocess.run(check,cwd=work,check=True)
    file=work/"tools/audio_trajectory.py"
    assert b"\r\n" not in file.read_bytes()
    with file.open("ab") as f: f.write(b"\n# changed\n")
    bad=subprocess.run(check,cwd=work,capture_output=True,text=True)
    assert bad.returncode != 0 and "exact stock B compiler" in bad.stderr


def test_audition_download_rejects_foreign_receipt_and_extra_files(tmp_path, monkeypatch):
    folder=tmp_path/"productions/nw24"
    folder.mkdir(parents=True)
    (folder/"README.md").write_text("candidate only\n")
    artifact=tmp_path/"artifact"
    data=artifact/"nw24"
    data.mkdir(parents=True)
    (data/"README.md").write_bytes((folder/"README.md").read_bytes())
    pcm=bytes(16)
    with wave.open(str(data/"candidate.wav"),"wb") as w:
        w.setparams((2,2,48000,0,"NONE","not compressed"))
        w.writeframes(pcm)
    contract={"version":1,"manifest":"test.song.json","pcm_sha256":hashlib.sha256(pcm).hexdigest(),
              "nwas_sha256":"a"*64,"frames":4}
    (folder/"audition.v1.json").write_text(json.dumps(contract))
    proof={"head":"b"*40,"base":"c"*40,"event_base":"a"*40,"merge":"d"*40,"tree":"e"*40,"run_id":1,"run_attempt":2,
           "tracks":["nw24"]}
    receipt = {**proof,"track":"nw24","manifest":"productions/nw24/test.song.json",
               "rate":48000,"channels":2,"bits":16,"frames":4,"clipped_samples":0,
               "pcm_sha256":contract["pcm_sha256"],"nwas_sha256":contract["nwas_sha256"],
               "wav_sha256":audio.digest_file(data/"candidate.wav"),"readme_sha256":audio.digest_file(folder/"README.md")}
    receipt.update(nwas_bytes=7, native_render_seconds=[0.1,0.2],
                   frame_plan_sha256=hashlib.sha256(b"frame,tick,sample\n0,0,0\n").hexdigest())
    monkeypatch.setattr(audio,"compile_payload",lambda _folder,_spec:(None,b"fixture"))
    (data/"receipt.json").write_text(json.dumps(receipt))
    monkeypatch.setattr(audio,"ROOT",tmp_path)
    audio.verify_delivery(artifact,proof)
    reject(lambda: audio.verify_delivery(artifact,{**proof,"run_attempt":1}))
    (data/"foreign.ogg").touch()
    reject(lambda: audio.verify_delivery(artifact,proof))
