"""Portable service and original-byte custody controls for the manual handoff only."""
from copy import deepcopy
from io import BytesIO
from pathlib import Path
import json
import sys
from threading import Event
import time
from types import SimpleNamespace
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"tools"),str(ROOT/"tools/ci")]
import film_local_delivery as delivery
import film_local_receive as verify
import film_local as local
from test_film_local_device import ROW, PEER, inventory

CTX = dict(source="1"*40,tree="2"*40,repository=delivery.REPOSITORY,run="100",attempt="1")
IDENTITY = ("200","2")


def test_registered_composition_receiver_keeps_source_and_endpoint_authority(tmp_path):
    import release_sample_delivery as samples

    data = {"child.nwgraph": b"neutral child", "score.json": b"neutral score"}
    for name, raw in data.items():
        (tmp_path / name).write_bytes(raw)
    target = {"inputs": {name: {"name": name, "role": role} for name, role in
                         (("child.nwgraph", "children"), ("score.json", "score"), ("readme", "docs"))},
              "end": 12000, "score_sha256": samples.rs.sha(b"compiled neutral score")}
    film = dict(width=1920, height=1080, rate=48000, score_end=12000, end=12000, score=b"compiled neutral score")

    def receiver(selected=target, inputs=data):
        observe, validate = samples.composition_source_contract(tmp_path, selected)
        for name, raw in inputs.items():
            dep = SimpleNamespace(name=name, size=len(raw), sha256=samples.rs.sha(raw))
            observe(dep)
            observe(dep)  # Stable repeated reads remain valid.
        return observe, validate

    observe, validate = receiver()
    assert validate(SimpleNamespace(**film)) is None
    with pytest.raises(ValueError, match="changed while resolving"):
        observe(SimpleNamespace(name="child.nwgraph", size=len(data["child.nwgraph"]), sha256="0" * 64))
    with pytest.raises(ValueError, match="dependency closure"):
        receiver(inputs={"score.json": data["score.json"]})[1](SimpleNamespace(**film))
    with pytest.raises(ValueError, match="dependency closure"):
        receiver(inputs={**data, "undeclared.nwgraph": b"unexpected"})[1](SimpleNamespace(**film))
    for content in (b"mutated child", b"different-size"):
        _, validate = receiver()
        (tmp_path / "child.nwgraph").write_bytes(content)
        with pytest.raises(ValueError, match="changed while reading"):
            validate(SimpleNamespace(**film))
        (tmp_path / "child.nwgraph").write_bytes(data["child.nwgraph"])
    for changes in (dict(width=1280), dict(height=720), dict(rate=44100), dict(score=b"foreign score"),
                    dict(score_end=11999), dict(end=12001)):
        with pytest.raises(ValueError, match="raster, soundtrack or endpoint"):
            receiver()[1](SimpleNamespace(**dict(film, **changes)))
    for changes in (dict(end=12001), dict(score_sha256="0" * 64)):
        with pytest.raises(ValueError, match="raster, soundtrack or endpoint"):
            receiver(dict(target, **changes))[1](SimpleNamespace(**film))


def test_whole_film_validation_hook_uses_one_actual_read_before_expensive_work(tmp_path, monkeypatch):
    import nw03_compiler as compiler
    import nw05_export as export
    import nw20_composition as composition
    import nw20_whole_film as whole
    import release_sample_delivery as samples

    fixture = ROOT / "fixtures/release-samples/chromatic-transit"
    for name in ("chromatic-transit.nwgraph", "orb.nwgraph", "step.song.json"):
        delivery.shutil.copyfile(fixture / name, tmp_path / name)
    target = {"inputs": {name: {"name": name, "role": role} for name, role in
                         (("orb.nwgraph", "children"), ("step.song.json", "score"))},
              "end": 12000, "score_sha256": "bf44bd3a2c13f93e7068c71c48b1ac47c88cd4cc27169f689421a7c12b834c9e"}
    # This control owns read/validation ordering, not native semantic hashing.
    monkeypatch.setattr(compiler.GraphDocument, "semantic_digest", lambda _: "sha256:v1:" + "1" * 64)
    def forbidden(*args, **kwargs):
        raise AssertionError("compiler, native helper or lowering reached before validation")
    monkeypatch.setattr(compiler, "_native_nw02_digest", forbidden)
    monkeypatch.setattr(whole, "compile_whole", forbidden)
    monkeypatch.setattr(whole, "lower_program", forbidden)
    original = composition.read
    admitted, order = [], []
    def actual_read(document, **kwargs):
        order.append("read")
        film = original(document, **kwargs)
        admitted.append(film)
        return film
    monkeypatch.setattr(composition, "read", actual_read)
    document = compiler.load_graph(tmp_path / "chromatic-transit.nwgraph")
    observe, validate = samples.composition_source_contract(tmp_path, target)
    def receive(film):
        order.append("validate")
        validate(film)
        return object()  # A validator's result must never replace the actual Film.
    class AtlasReached(RuntimeError):
        pass
    def atlas(film, extent):
        assert film is admitted[0] and extent == (1920, 1080)
        order.append("atlas")
        raise AtlasReached("after one validated ordinary read")
    monkeypatch.setattr(whole, "overlay_atlas", atlas)
    with pytest.raises(AtlasReached):
        export.export_film_composition(document, tmp_path / "not-exported", settings=export.ExportSettings(),
            generic_assets=True, observe_source=observe, validate_read=receive)
    assert order == ["read", "validate", "atlas"] and len(admitted) == 1
    assert not (tmp_path / "not-exported").exists()

    order.clear(); admitted.clear()
    observe, validate = samples.composition_source_contract(tmp_path, dict(target, score_sha256="0" * 64))
    with pytest.raises(export.ExportError, match="raster, soundtrack or endpoint"):
        export.export_film_composition(document, tmp_path / "rejected", settings=export.ExportSettings(),
            generic_assets=True, observe_source=observe, validate_read=validate)
    assert order == ["read"] and len(admitted) == 1 and not (tmp_path / "rejected").exists()

    # Normal composition admission still runs before the validation-only hook.
    document.nodes["shot"].params["duration"] = ["2000000000"]
    with pytest.raises(export.ExportError, match="clip window"):
        export.export_film_composition(document, tmp_path / "invalid", settings=export.ExportSettings(),
            generic_assets=True, observe_source=observe, validate_read=forbidden)
    assert len(admitted) == 1 and not (tmp_path / "invalid").exists()


def test_legacy_sample_composition_uses_the_same_validation_receiver(tmp_path, monkeypatch):
    import release_sample_delivery as samples

    calls = []
    film = object()
    document = object()
    def contract(folder, target):
        assert folder == tmp_path and target == {"registered": True}
        def observe(dep): calls.append(("observe", dep))
        def validate(value):
            assert value is film
            calls.append(("validate", value))
        return observe, validate
    def read(value, *, observe_source):
        assert value is document
        calls.append(("read", value)); observe_source("neutral")
        return film
    monkeypatch.setattr(samples, "composition_source_contract", contract)
    monkeypatch.setattr(samples.nw03_compiler, "load_graph", lambda _: document)
    monkeypatch.setattr(samples.nw20_composition, "read", read)
    assert samples.composition(tmp_path, "neutral", {"registered": True}) is film
    assert [row[0] for row in calls] == ["read", "observe", "validate"]


def service_shape():
    def run(run_id,attempt,event,path):
        return dict(id=int(run_id),run_attempt=int(attempt),event=event,path=path,
                    repository=dict(full_name=CTX["repository"]),head_repository=dict(full_name=CTX["repository"]),
                    head_sha=CTX["source"],head_branch="main",status="completed",conclusion="success",
                    run_started_at="2026-01-03T00:00:00Z",updated_at="2026-01-03T00:03:00Z")
    current = run("100","1","workflow_dispatch",delivery.WORKFLOW)
    production = run(*IDENTITY,"push",delivery.DISTRIBUTION)
    success = dict(status="completed",conclusion="success")
    names = ["plan",*("demo-sample."+s+" / verify-and-publish" for s in local.SLUGS)]
    jobs = [dict(name=name,run_id=200,run_attempt=2,head_sha=CTX["source"],**success,
            steps=[dict(name=delivery.PUBLISHED if i else delivery.PLANNED,**success)]) for i,name in enumerate(names)]
    items = ["production-plan-200-2",
             *(f"demo-{delivery.production.artifact_key('sample.'+s)}-FHD-QHD-UHD-{CTX['source']}-attempt-2"
               for s in local.SLUGS)]
    artifacts = [dict(name=name,expired=False,id=i+1,size_in_bytes=16,digest="sha256:"+"c"*64,
                 workflow_run=dict(id=200,head_sha=CTX["source"]),created_at="2026-01-03T00:02:00Z")
                 for i,name in enumerate(items)]
    repo = {"/git/ref/heads/main":dict(object=dict(sha=CTX["source"])),
            "/git/commits/"+CTX["source"]:dict(sha=CTX["source"],tree=dict(sha=CTX["tree"])),
            "/actions/runs/100":current,"/actions/runs/200":production}
    return repo,jobs,artifacts


def authenticate(repo,jobs,artifacts):
    api = SimpleNamespace(get=repo.__getitem__,all_items=lambda url,key:jobs if key=="jobs" else artifacts)
    end = time.monotonic()+2
    delivery.recheck(api,CTX,IDENTITY,end)
    return delivery.selected_production(api,CTX,IDENTITY,end)


def test_one_exact_successful_main_attempt_and_four_publications():
    repo,jobs,artifacts = service_shape()
    assert [r["id"] for r in authenticate(repo,jobs,artifacts)] == [1,2,3,4,5]
    for mutation in (lambda r,j,a:r["/git/ref/heads/main"]["object"].update(sha="3"*40),
                     lambda r,j,a:r["/actions/runs/200"].update(run_attempt=3),
                     lambda r,j,a:r["/actions/runs/200"].update(event="workflow_dispatch"),
                     lambda r,j,a:r["/actions/runs/200"].update(conclusion="cancelled"),
                     lambda r,j,a:r["/actions/runs/200"]["head_repository"].update(full_name="foreign/repo"),
                     lambda r,j,a:j[0].update(run_attempt=1),
                     lambda r,j,a:j[-1]["steps"][0].update(conclusion="skipped"),
                     lambda r,j,a:j.pop(),
                     lambda r,j,a:a[0].update(expired=True),
                     lambda r,j,a:a[2].update(created_at="2025-01-01T00:00:00Z"),
                     lambda r,j,a:a[-1]["workflow_run"].update(id=100),
                     lambda r,j,a:a.append(a[-1]),
                     lambda r,j,a:a[-1].update(name="production-input-foreign")):
        case = deepcopy((repo,jobs,artifacts))
        mutation(*case)
        with pytest.raises(ValueError):
            authenticate(*case)


def test_verified_download_checks_bytes_before_any_extraction(tmp_path):
    raw = BytesIO()
    with zipfile.ZipFile(raw,"w") as archive:
        archive.writestr("a",b"hello")
    data = raw.getvalue()
    item = dict(name="fixture",id=17,sha256=local.shared.digest(data),bytes=len(data))
    api = SimpleNamespace(open=lambda _:BytesIO(data))
    for changes in (dict(sha256="0"*64),dict(bytes=len(data)+1)):
        with pytest.raises(ValueError,match="wrong service"):
            delivery.download(api,dict(item,**changes),tmp_path,time.monotonic()+1)
        assert not (tmp_path/"17").exists()
        (tmp_path/"17.zip").unlink()
    assert (delivery.download(api,item,tmp_path,time.monotonic()+1)/"a").read_bytes()==b"hello"


def test_api_secret_does_not_reach_plan_or_build_children(monkeypatch,tmp_path):
    import product_plan as pp
    import os
    import subprocess
    plan = dict(revision=CTX["source"],tree=CTX["tree"],id="b"*64,delivery="film-local",
                film_local=dict(production_run="200",production_attempt="2",targets=["sample."+s for s in local.SLUGS]))
    def child(*args):
        subprocess.run([sys.executable,"-I","-c","import os;assert not set(os.environ)&{'GH_TOKEN','GITHUB_TOKEN'}"],
                       check=True)
        return dict(index="e"*64, launcher="f"*64)
    monkeypatch.setattr(pp,"check",child)
    monkeypatch.setattr(delivery,"build",child)
    for k,v in dict(PLAN=json.dumps(plan),GITHUB_REPOSITORY=CTX["repository"],GITHUB_RUN_ID="100",
                    GITHUB_RUN_ATTEMPT="1",GITHUB_OUTPUT=str(tmp_path/"out"),GH_TOKEN="fake",
                    GITHUB_TOKEN="fake").items():
        monkeypatch.setenv(k,v)
    delivery.dispatch("build")
    assert "fake" not in (tmp_path/"out").read_text()
    monkeypatch.setenv("GH_TOKEN","synthetic")
    monkeypatch.setenv("GITHUB_TOKEN","synthetic")
    monkeypatch.setenv("GITHUB_SHA",CTX["source"])
    def stop_after_git(plan):
        child()
        raise RuntimeError("no API requests in portable control")
    monkeypatch.setattr(pp,"check",stop_after_git)
    with pytest.raises(RuntimeError, match="no API requests"):
        delivery.service.main(["--source",CTX["source"],"--profile","film-local"])


def test_owned_film_local_deadline_and_retirement_scratch(tmp_path, monkeypatch):
    # The second clock reading is later than the calculation of the allowance.
    clock = iter((1.0, 3.0, 95.0, 96.0)).__next__
    owner = delivery.native_owner(121.0, 360, clock=clock)
    assert (owner.work_end, owner.hard_end) == (101.0, 121.0)
    windows = []

    def run(name, args, *, window, emit, emit_stderr, **_):
        windows.append(window)
        emit(b"exact stdout\r\n")
        emit_stderr(b"separate stderr\r\n")
        return delivery.runner_budget.bounded_build.Result("succeeded", 0, None, (), True, True, b"")

    # The probe itself and retirement both use their original caps.
    monkeypatch.setattr(delivery.runner_budget.bounded_build, "run_command", run)
    result = delivery.setup_probe(owner, owner.family(), "golden", [tmp_path / "helper", "field-digest"],
                                  cwd=tmp_path, timeout=30)
    assert (windows[0].work_end, windows[0].effective_hard_end) == (101.0, 121.0)
    assert (result.stdout, result.stderr) == ("exact stdout\r\n", "separate stderr\r\n")
    with pytest.raises(ValueError, match="expired"):
        delivery.native_owner(121.0, 360, clock=iter((1.0, 101.0)).__next__)

    monkeypatch.setattr(delivery.tempfile, "tempdir", str(tmp_path))
    with pytest.raises(KeyboardInterrupt):
        with delivery.handoff_scratch(True) as retained:
            (retained / "first-fault").write_text("unconfirmed descendants")
            raise KeyboardInterrupt
    assert (retained / "first-fault").is_file()
    with delivery.handoff_scratch(True) as released:
        (released / "complete").touch()
    assert not released.exists()


def test_owned_film_local_fhd_reuses_the_build_only_after_retirement(tmp_path, monkeypatch):
    import independent_builds

    candidate_input = tmp_path / "inputs"
    candidate_input.mkdir()
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    ctx = dict(CTX, plan_id="a" * 64)
    selection = {"pr": "228", "source_ref": "refs/heads/topic"}
    candidate = dict(selection, role=delivery.service.LOCAL_PR_ROLE, base="b" * 40)
    original = {"context": ctx, "binding": {"production": candidate}, "seconds": 1}
    delivery.save(candidate_input / "inputs.json", original)
    monkeypatch.setattr(delivery, "INPUT", candidate_input)
    monkeypatch.setattr(delivery.sys, "platform", "win32")
    monkeypatch.setattr(delivery, "require_candidate_worker", lambda *_: None)
    monkeypatch.setattr(delivery.runner_budget, "hosted_build_slots", lambda: 3)
    targets = [{"id": "sample." + slug, "kind": "sample", "slug": slug} for slug in local.SLUGS]
    monkeypatch.setattr(delivery, "candidate_targets", lambda _: targets)
    monkeypatch.setattr(delivery, "demo_row", lambda out, slug, target: {"slug": slug})
    helper_sha = "b" * 64
    predecessor = []
    calls = []
    end = time.monotonic() + 120

    def prepare(root, bounds, source, *, parent):
        assert root == scratch and bounds == (120, 20) and source == ctx["source"]
        assert parent.work_end == end - 20 and parent.hard_end == end
        predecessor.append(source)
        return {"NW_CI_SHARED_DIGEST_HELPER": str(root / "nw02-predecessor/nw_graph_cli.exe"),
                "NW_CI_SHARED_DIGEST_SHA256": helper_sha, "NW_CI_SHARED_DIGEST_SOURCE": source}

    def run(name, args, *, cwd, env, family, window):
        slug = local.SLUGS[len(calls)]
        assert name == f"film-local/FHD/{slug}" and cwd == ROOT
        assert env["NW_CI_CPU_SLOTS"] == env["CMAKE_BUILD_PARALLEL_LEVEL"] == "3"
        assert window.work_end == end - 20 and window.effective_hard_end == end
        assert env["NW_CI_SHARED_DIGEST_SHA256"] == helper_sha and env["NW_CI_SHARED_DIGEST_SOURCE"] == ctx["source"]
        assert args[1:5] == ["-u", str(Path(delivery.__file__)), "export-candidate", "--request"]
        request = Path(args[5])
        row = delivery.read(request)
        assert row["target"] == "sample." + slug and row["deadline"] == end - 20
        calls.append(name)
        if len(calls) == 2:
            fault = family.fail(name, "descendants-after-exit", "live descendant after exit zero")
            return delivery.runner_budget.bounded_build.Result("failed", 0, fault, (), False, True, b"")
        folder = candidate_input / "production" / slug
        folder.mkdir()
        receipt = folder / delivery.production.RECEIPT
        delivery.save(receipt, row)
        delivery.save(request.parent / "result.json", dict(row, receipt=delivery.sha(receipt)))
        return delivery.runner_budget.bounded_build.Result("succeeded", 0, None, (), True, True, b"")

    monkeypatch.setattr(independent_builds, "prepare_shared_digest_for_checkout", prepare)
    monkeypatch.setattr(delivery.runner_budget.bounded_build, "run_command", run)
    with pytest.raises(delivery.runner_budget.BoundedCommandFailure, match="live descendant after exit zero"):
        delivery.build_candidate_films(ctx, selection, scratch, end)
    assert len(predecessor) == 1 and len(calls) == 2
    assert delivery.read(candidate_input / "inputs.json") == original
    assert not (candidate_input / "production" / local.SLUGS[2]).exists()



def test_owned_export_child_validates_actual_editable_film_before_export(tmp_path, monkeypatch):
    import nodewerkc
    import nw03_compiler as compiler
    from ci import release_inputs

    if sys.platform != "linux":
        return  # The hosted Windows selector and candidate exercise the native path.
    source = delivery.production.git(ROOT, "rev-parse", "HEAD").decode().strip()
    ctx = dict(CTX, source=source, plan_id="a" * 64)
    candidate = {"role": delivery.service.LOCAL_PR_ROLE, "pr": "228", "source_ref": "refs/heads/topic", "base": source}
    target, = delivery.candidate_targets(ctx, ("theta",))
    helper = compiler._ensure_nw02_digest_binary()
    assert helper is not None, "portable native digest helper required for actual closure test"
    inputs = tmp_path / "inputs"
    (inputs / "production").mkdir(parents=True)
    delivery.save(inputs / "inputs.json", {"context": ctx, "binding": {"production": candidate}, "seconds": 1})
    scratch = tmp_path / "scratch"
    folder = scratch / "theta"
    folder.mkdir(parents=True)
    shared_helper = scratch / "nw02-predecessor/nw_graph_cli.exe"
    shared_helper.parent.mkdir()
    delivery.shutil.copy2(helper, shared_helper)
    dxc = tmp_path / "dxc.exe"
    dxc.touch()
    digest = delivery.sha(shared_helper)
    monkeypatch.setenv("NW_CI_SHARED_DIGEST_HELPER", str(shared_helper))
    monkeypatch.setenv("NW_CI_SHARED_DIGEST_SHA256", digest)
    monkeypatch.setenv("NW_CI_SHARED_DIGEST_SOURCE", source)
    monkeypatch.setattr(delivery, "INPUT", inputs)
    monkeypatch.setattr(delivery, "require_candidate_worker", lambda *_: None)
    monkeypatch.setattr(delivery.shutil, "which", lambda _: str(dxc))
    monkeypatch.setattr(delivery.production, "pe_imports", lambda _: ["kernel32.dll"])
    monkeypatch.setattr(delivery.production, "verify_build_facts", lambda *_: None)
    monkeypatch.setattr(release_inputs, "configuration", lambda _: {"fixture": True})
    captured = []

    def export(args):
        assert args[0] == "export" and args[args.index("--render-profile") + 1] == "1080p"
        assert args[args.index("--film-build-dir") + 1] == str(scratch / "shared-film-build")
        assert compiler._PARALLEL_DIGEST_HELPER.get()[0] == folder / "nw_graph_cli.exe"
        captured.append(args)
        player = Path(args[2])
        player.write_bytes(b"PE fixture")
        exported = player.with_suffix(".export")
        exported.mkdir()
        (exported / "film.nwp").write_bytes(b"package fixture")
        (exported / "composition.json").write_text("{}")
        return 0

    monkeypatch.setattr(nodewerkc, "main", export)
    monkeypatch.setattr(delivery, "candidate_targets", lambda *_: [target])
    request = folder / "request.json"
    delivery.save(request, {"context": ctx, "candidate": candidate, "target": target["id"],
                            "helper_sha256": digest, "deadline": time.monotonic() + 90})
    delivery.export_candidate_worker(request)
    assert len(captured) == 1 and (folder / "result.json").is_file()
    (folder / "result.json").unlink()
    delivery.shutil.rmtree(folder / "FHD")
    delivery.shutil.rmtree(inputs / "production/theta")
    monkeypatch.setattr(delivery, "candidate_targets", lambda *_: [dict(target, score_sha256="0" * 64)])
    with pytest.raises(ValueError, match="wrong native raster, soundtrack or endpoint"):
        delivery.export_candidate_worker(request)
    assert len(captured) == 1 and not (folder / "result.json").exists()


def test_film_local_linux_owner_keeps_queued_and_finished_work_inside_cutoff(tmp_path):
    import os
    from ci.linux_owned import Command, LinuxOwner

    if sys.platform != "linux":
        return
    start = time.monotonic()
    env = dict(os.environ)
    marker = tmp_path / "queued"
    cmds = [Command("first", [sys.executable, "-c", "import time; time.sleep(.2)"], tmp_path, env, 2),
            Command("queued", [sys.executable, "-c", f"from pathlib import Path; Path({str(marker)!r}).touch()"],
                    tmp_path, env, 2, deadline=start + .10)]
    with pytest.raises(RuntimeError, match="queued: work deadline before admission"):
        LinuxOwner(3, 1, hard_end=start + 4).run(cmds, workers=1)
    assert not marker.exists()

    cutoff = time.monotonic() + .5
    def slow_finish():
        time.sleep(max(0, cutoff - time.monotonic()) + .025)
    with pytest.raises(RuntimeError, match="work deadline exceeded during result verification"):
        LinuxOwner(2, 1).run([Command("finish", [sys.executable, "-c", "pass"], tmp_path, env, 2,
                                      slow_finish, deadline=cutoff)], workers=1)

    pid_file = tmp_path / "descendant"
    leader = ("import pathlib,subprocess,sys; p=subprocess.Popen([sys.executable,'-c','import time; time.sleep(20)']); "
              "pathlib.Path(sys.argv[1]).write_text(str(p.pid))")
    with pytest.raises(RuntimeError, match="descendants remain after exit"):
        LinuxOwner(3, 1).run([Command("leaked", [sys.executable, "-c", leader, str(pid_file)], tmp_path, env, 2)], workers=1)
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid_file.read_text()), 0)


def test_candidate_linux_pool_joins_exact_four_films_and_gallery_with_one_pinned_archive(tmp_path, monkeypatch):
    if sys.platform != "linux":
        return
    import nw03_compiler as compiler

    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setattr(delivery, "require_candidate_worker", lambda *_: None)
    monkeypatch.setattr(delivery.runner_budget, "build_slots", lambda: 5)
    monkeypatch.setattr(delivery.runner_budget, "linux_available_memory", lambda: 14 << 30)
    helper_source = tmp_path / "helper.cpp"
    helper_source.write_text("int main() { return 0; }\n")
    monkeypatch.setattr(compiler, "_nw02_digest_sources", lambda: [helper_source])
    anchors = {"id": "42", "index": "5" * 64}
    packet = tmp_path / anchors["id"]
    production = packet / "production"
    for slug in local.SLUGS:
        folder = production / slug
        folder.mkdir(parents=True)
        delivery.save(folder / delivery.production.RECEIPT, {"target": slug})
    ctx = dict(CTX, plan_id="a" * 64)
    candidate = {"role": delivery.service.LOCAL_PR_ROLE, "pr": "228", "source_ref": "refs/heads/topic", "base": "b" * 40}
    monkeypatch.setattr(local, "verify", lambda *args: dict(ctx, production=candidate, files=[]))
    observed = []
    monkeypatch.setattr(delivery, "verify_packet_metadata", lambda p, c, binding, root, pins, end: observed.append(binding))
    script = """
import json, os, sys, time
from pathlib import Path
import solid_surface_shader_verify as replay
request = Path(sys.argv[1])
row = json.loads(request.read_bytes())
folder = request.parent
work = folder.parent
assert os.getpgrp() == os.getpid() and os.environ['NW_CI_CPU_SLOTS'] == '2'
assert Path(os.environ['TMPDIR']).parent == folder and (folder / 'nw_graph_cli').is_file()
cache = work / 'replay-dxc' / 'official.tar.gz'
data = b'pinned candidate archive fixture'
replay.ARCHIVE_SIZE = len(data)
replay.ARCHIVE_SHA256 = replay.sha(data)
read_original = replay._official_archive_bytes
def acquire(path=None):
    if path is not None:
        return read_original(path)
    with (work / 'downloads').open('ab') as stream:
        stream.write(b'1')
    return data
replay._official_archive_bytes = acquire
with replay.shared_replay_archive(cache, owned_group=True):
    assert replay._shared_archive_bytes(cache) == data
if row['target'] == sys.argv[2]:
    while not (work / 'gallery-live').is_file():
        assert time.monotonic() < row['deadline']
        time.sleep(.01)
if row['role'] == 'gallery':
    (work / 'gallery-live').touch()
    demo, proof = None, {'distinct_compiles': 5, 'matched_slots': 8}
else:
    demo, proof = {'target': 'sample.' + row['target'], 'receipt': row['input']}, None
(folder / 'result.json').write_text(json.dumps(dict(row, demo=demo, proof=proof)))
"""
    monkeypatch.setenv("PYTHONPATH", str(ROOT / "tools/ci"))
    monkeypatch.setattr(delivery, "worker_command", lambda _, request:
                        [sys.executable, "-c", script, str(request), local.SLUGS[-1]])
    delivery.verify_candidate_packet(ctx, candidate, packet, anchors, tmp_path, time.monotonic() + 300)
    assert len(observed) == 1 and observed[0]["production"] == candidate
    assert [row["target"] for row in observed[0]["demos"]] == ["sample." + slug for slug in local.SLUGS]
    work = tmp_path / "candidate-verifier"
    assert (work / "downloads").read_bytes() == b"1"
    folder = work / "gallery"
    saved = delivery.read(folder / "result.json")
    delivery.save(folder / "result.json", dict(saved, role="FHD"))
    with pytest.raises(ValueError, match="foreign or incomplete"):
        delivery.check_worker_result(folder, delivery.read(folder / "request.json"), [])


def test_owned_film_local_reader_starts_after_runtime_while_probe_is_live(tmp_path, monkeypatch):
    import common_reader_transfer
    import focused_native_setup
    import release_inputs
    names = ("cmake.exe", "ninja.exe", "clang-cl.exe", "lld-link.exe", "cl.exe", *focused_native_setup.DXC_FILES)
    for name in names:
        (tmp_path / name).write_bytes(name.encode())
    monkeypatch.setattr(delivery.shutil, "which", lambda name: str(tmp_path / name))
    monkeypatch.setattr(delivery.runner_budget, "hosted_build_slots", lambda: 5)
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    sdk = "10.0.26100.0"
    monkeypatch.setenv("WindowsSDKVersion", sdk)
    bootstrap = {"schema_version": "1", "source_commit": CTX["source"], "visual_studio": {"windows_sdk_version": sdk},
                 "tools": {key: {"executable": str(tmp_path / name)} for key, name in
                           (("CMake", "cmake.exe"), ("Ninja", "ninja.exe"), ("LLVM clang-cl/lld-link", "clang-cl.exe"),
                            ("DXC", "dxc.exe"))}}
    bootstrap["tools"]["LLVM clang-cl/lld-link"]["linker_executable"] = str(tmp_path / "lld-link.exe")
    delivery.save(tmp_path / "nw01-bootstrap-provenance.json", bootstrap)
    monkeypatch.setattr(release_inputs, "configuration", lambda _: {})
    monkeypatch.setattr(delivery, "verify_native_tools", lambda *_: {key: (None, value) for key, value in
                        (("NW_BUILD_PROFILE", "release"), ("NW_CI_FAST_BUILD", "OFF"), ("NW_ENABLE_DLSS", "OFF"),
                         ("NW_ACTIVE_TOOLCHAIN_ID", "msvc-ltcg"))})
    monkeypatch.setattr(focused_native_setup, "tracked_inputs", lambda _: [])
    monkeypatch.setattr(common_reader_transfer, "source_objects", lambda _: {})
    version = delivery.read(ROOT / "tools/nw01/tool-version-identities.json")["dxc"]["1.8.2407"]["reported_banner"]
    version += " (416fab6b5); dxil.dll: 1.8(101.8.2407.12)"
    calls = []
    probe_live, reader_started, runtime_exited = Event(), Event(), Event()

    def run(name, args, *, cwd, env, family, window, emit=None, emit_stderr=None):
        calls.append(name)
        assert all(isinstance(arg, str) for arg in args)
        if name == "film-local/setup/dxc-version":
            assert args == [str(tmp_path / "dxc.exe"), "--version"]
            assert 0 < window.work_end - time.monotonic() <= 20 and window.cleanup_reserve == 20
            emit_stderr((version + "\r\n").encode())
        elif name == "film-local/setup/golden":
            assert args == [str(tmp_path / "runtime/nw_graph_cli.exe"), "field-digest"]
            assert 0 < window.work_end - time.monotonic() <= 30 and window.cleanup_reserve == 20
            emit((ROOT / "fixtures/graphs/golden-field-digests.json").read_bytes())
            emit_stderr(b"test diagnostic is not structured stdout\r\n")
        elif name == "runtime-reader/runtime/build":
            assert args[-2:] == ["--parallel", "3"]
            output = tmp_path / "runtime"
            (output / "shaders/generated").mkdir(parents=True)
            (output / "nw_graph_cli.exe").touch()
            for header in focused_native_setup.RUNTIME_HEADERS:
                (output / "shaders/generated" / header).touch()
            runtime_exited.set()
        elif name == "runtime-reader/reader/configure":
            assert runtime_exited.is_set() and probe_live.wait(3)
            assert env["NW_CI_CPU_SLOTS"] == "3"
            assert "-DNW_STUDIO_RUNTIME_BUILD_DIR=" + str(tmp_path / "runtime") in args
            reader_started.set()
        elif name == "runtime-reader/reader/build":
            output = tmp_path / "studio/generated/nw08-authoring-runtime"
            output.mkdir(parents=True)
            (tmp_path / "studio" / local.device.READER).touch()
            for filename in ("package_player.cpp", "package_player.h"):
                (output / filename).touch()
        elif name == "probe/build":
            assert args[-2:] == ["--parallel", "2"]
            (tmp_path / "probe").mkdir()
            (tmp_path / "probe" / local.PROBE).touch()
            probe_live.set()
            assert reader_started.wait(3), "reader waited for the unrelated probe to retire"
        return delivery.runner_budget.bounded_build.Result("succeeded", 0, None, (), True, True, b"")

    monkeypatch.setattr(delivery.runner_budget.bounded_build, "run_command", run)
    start = time.monotonic()
    _, _, facts = delivery.build_tools(tmp_path, CTX["source"], start + 480)
    assert facts["slots"] == 5 and facts["tools"]["dxc_banner"] == version
    assert calls[0] == "film-local/setup/dxc-version" and calls[-1] == "film-local/setup/golden"


def test_choice_only_receiver_reopens_original_inventory_and_emits_no_private_identity(tmp_path,monkeypatch):
    root = tmp_path / "packet"
    (root/"tools").mkdir(parents=True)
    (root/"tools/launch-template.ps1.in").write_bytes((local.HERE/"launch-template.ps1.in").read_bytes())
    (root/"run-local.ps1").write_bytes(b"fixture")
    def probe(root,output,deadline,*args):
        start = time.perf_counter()*1000
        output.mkdir()
        (output/"stderr.bin").write_bytes(b"")
        doc = inventory(ROW,PEER)
        local.save(output/"stdout.bin",doc)
        end = time.perf_counter()*1000
        local.save(output/"launch.json",dict(argv=[local.PROBE,*args],pid=1,elapsed_ms=end-start,start_qpc_ms=start,
                   end_qpc_ms=end,returncode=0,timed_out=False,presentmon=None,presentmon_error=None,
                   stdout_sha256=local.sha(output/"stdout.bin"),stderr_sha256=local.sha(output/"stderr.bin")))
        return doc
    monkeypatch.setattr(local,"probe_call",probe)
    anchors = dict(archive="d"*64,index="e"*64)
    doc = dict(CTX,demos=[{"presentation_end":1}]*4)
    doc["files"] = local.files(root,local.INDEX,time.monotonic()+1)
    assert local.collect(root,doc,anchors,[None,None])==3
    folder = next(p for p in tmp_path.glob("private-result-*") if p.is_dir())
    record,public = verify.replay(root,doc,anchors,folder,time.monotonic()+5)
    assert public["outcome"]=="choice-required" and public["frames"]==0 and set(public)=={
            "schema","source","tree","profile","tier","outcome","arms","frames","maximum_anchor_error","films","reason"}
    for private in (record["nonce"],ROW["adapter_luid"],ROW["adapter_name"],str(tmp_path),anchors["index"]):
        assert private not in json.dumps(public)
    launch = folder/"inventory/launch.json"
    valid = local.read(launch)
    for changes in (dict(pid=False),dict(pid=0),dict(elapsed_ms=True),dict(start_qpc_ms=False),dict(end_qpc_ms=valid["start_qpc_ms"]+60001),
                    dict(start_qpc_ms=valid["end_qpc_ms"]+1),dict(elapsed_ms=valid["elapsed_ms"]+10),dict(end_qpc_ms=0)):
        local.save(launch,dict(valid,**changes))
        altered = dict(record, files=local.files(folder,local.RECEIPT,time.monotonic()+2))
        local.save(folder/local.RECEIPT,altered)
        with pytest.raises(ValueError,match="unverified probe"):
            verify.replay(root,doc,anchors,folder,time.monotonic()+2)
    local.save(launch,valid)
    record["capture"]["frames_submitted"] = 1
    local.save(folder/local.RECEIPT,record)
    with pytest.raises(ValueError,match="preflight-only"):
        verify.replay(root,doc,anchors,folder,time.monotonic()+1)


def test_source_pins_restore_exact_helper_subset_without_ambient_python(tmp_path):
    import subprocess
    for target,source in delivery.tracked().items():
        local.shared.copy_member(tmp_path,target,(ROOT/source).read_bytes())
    subprocess.run([sys.executable,"-I","-B","-c",
                 "import sys,importlib,pathlib;sys.path.insert(0,str(pathlib.Path.cwd()/'tools'));"
                 "import film_local as f;[importlib.import_module(n[:-3]) for n in f.shared.HELPERS]"],
                 cwd=tmp_path,check=True)


def test_release_linker_metadata_without_cache_and_exact_cross_platform_rules(tmp_path):
    binaries = {"CMAKE_CXX_COMPILER":"cl.exe","CMAKE_LINKER":"link.exe","CMAKE_MAKE_PROGRAM":"ninja.exe"}
    for name in (*binaries.values(),"other.exe"):
        (tmp_path/name).write_bytes(name.encode())
    release = {"tools":{k:local.sha(tmp_path/v) for k,v in binaries.items()}}
    metadata = tmp_path/"CMakeFiles/4/CMakeCXXCompiler.cmake"
    metadata.parent.mkdir(parents=True)
    metadata.write_text(f'set(CMAKE_CXX_COMPILER "{tmp_path}/cl.exe")\nset(CMAKE_LINKER "{tmp_path}/link.exe")\n')
    cache = tmp_path/"CMakeCache.txt"
    cache.write_text(f"CMAKE_MAKE_PROGRAM:FILEPATH={tmp_path}/ninja.exe\nCMAKE_BUILD_TYPE:STRING=Release\n"
                     "CMAKE_GENERATOR:INTERNAL=Ninja\n")
    delivery.verify_native_tools(tmp_path,release)
    pristine = cache.read_text()
    cache.write_text(pristine+f"CMAKE_LINKER:FILEPATH={tmp_path}/other.exe\n")
    with pytest.raises(ValueError,match="linker"):
        delivery.verify_native_tools(tmp_path,release)
    cache.write_text(pristine)
    metadata.write_text(metadata.read_text()+f'set(CMAKE_CXX_COMPILER_LINKER "{tmp_path}/other.exe")\n')
    with pytest.raises(ValueError,match="linker"):
        delivery.verify_native_tools(tmp_path,release)
    raw = (ROOT/"tools/nw01/tool-version-identities.json").read_bytes().replace(b"\r\n",b"\n")
    assert delivery.version_rule_hashes(ROOT)=={local.shared.digest(raw),local.shared.digest(raw.replace(b"\n",b"\r\n"))}


def test_reopen_complete_synthetic_observation_and_reject_resealed_retirement_swap(tmp_path,monkeypatch):
    """Real pipes and exits with synthetic process output, never a device test."""
    import subprocess
    from test_nw11_advanced_gpu import _host_observation
    from test_film_local_device import snapshot
    root = tmp_path/"verified"
    (root/"bin").mkdir(parents=True)
    (root/"bin"/local.device.READER).write_bytes(b"fixture")
    doc = dict(CTX,demos=[dict(clips=[dict(label="first",begin=0,end=10)],presentation_end=10,score_end=10,
                                    audio_version=2,score_sha256="b"*64)]*4)
    for arm in local.pixels.ARMS:
        path = root/"pair"/arm/"scene.nwp"
        path.parent.mkdir(parents=True)
        path.write_bytes(arm.encode())
    saved = _host_observation(ROW["device_id"])
    saved["nvidia_smi_xml"] = saved["nvidia_smi_xml"].replace("<uuid>","<product_name>RTX</product_name><uuid>")
    partial = dict(raw={k:saved[k] for k in local.gpu.IDENTITY_FIELDS},
                   errors=dict.fromkeys(local.gpu.OPERATING_FIELDS,"unavailable"))
    def telemetry(*args,checkpoint,**kwargs):
        checkpoint(partial)
        return partial
    monkeypatch.setattr(local.gpu,"observe_physical_identity",telemetry)
    child = subprocess.Popen
    def launch(argv,**kwargs):
        name = Path(argv[0]).name
        if name == local.PROBE:
            reply = inventory(ROW) if argv[1]==local.device.INVENTORY_FLAG else snapshot()
            code = "print("+repr(json.dumps(reply))+")"
        else:
            assert kwargs["env"]["NODEWERK_ADAPTER_LUID"]==ROW["adapter_luid"]
            code = "import sys;print('NODEWERK_SELECTED_ADAPTER_LUID="+ROW["adapter_luid"]+"',file=sys.stderr,flush=True)\n"
            if name == local.PLAYER:
                assert len(argv)==1
                code += """print('NW20_PRESENTED_CUE=cue:0 name:"first" tick:0',flush=True)
print('NW20_AUDIO_FORMAT=NWAS2 NW20_SCORE_SHA256='+'b'*64)
print('NW20_PLAYBACK=natural tick:10 visible_cues:1 coda:0 presentation_end_tick:10 closing_caption_presented:0')
print('NW20_LAST_CUE=0 AUDIO_UNDERRUNS=0 AUDIO_CLOCK_DISCONTINUITIES=0')"""
            else:
                assert name==local.device.READER
                package = Path(argv[2])
                key = dict(local.device.reader_identity(snapshot()),adapter_identity_queried=True,package_sha256=local.sha(package))
                stats = dict(key, width=160,height=90,session_renders=1,frames_rendered=1,fence_retired=True,
                             post_initialization_allocation_violation=False)
                code += f"""import json,struct,pathlib
def emit(**row): print(json.dumps(row),flush=True)
emit(event='ready',**{key!r})
assert input()=='render 540000'
out=pathlib.Path({argv[11]!r})
raw=bytearray(struct.pack('<4f',0,0,0,1)*14400)
for (x,y),rgb in zip({local.source.ANCHORS!r},{local.pixels.RGB[package.parent.name]!r}):
    struct.pack_into('<3f',raw,16*(y*160+x),*rgb)
(out/'tick_540000.rgba32f').write_bytes(raw)
(out/'stats.json').write_text(json.dumps({stats!r}))
emit(event='rendered',ok=True,tick=540000,capture=True,stats=True,exit_code=0)
assert input()=='quit'
emit(event='shutdown',ok=True,fence_retired=True,session_renders=1)"""
        kwargs["cwd"] = tmp_path
        return child([sys.executable,"-I","-c",code],**kwargs)
    monkeypatch.setattr(subprocess,"Popen",launch)
    monkeypatch.setattr(local,"verify",lambda *a:doc)
    anchors = dict(archive="d"*64,index="e"*64)
    assert local.collect(root,doc,anchors,[None,None])==0
    dest = next(path for path in tmp_path.glob("private-result-*") if path.is_dir())
    record, summary = verify.replay(root,doc,anchors,dest,time.monotonic()+5)
    assert summary["outcome"]=="complete" and summary["frames"]==2 and len(summary["films"])==4
    # A selected-arm failure can follow only a completed original stock arm.
    import shutil
    partial_dest = tmp_path/"partial"
    shutil.copytree(dest,partial_dest)
    for name in (*local.SLUGS,"final"):
        shutil.rmtree(partial_dest/name)
    incomplete = deepcopy(record)
    incomplete.update(status="incomplete",failure=dict(phase="gallery",error="fixture"),
                      phases=record["phases"][:2],films={},gallery=None)
    def reopen_partial():
        incomplete["files"] = local.files(partial_dest,local.RECEIPT,time.monotonic()+2)
        local.save(partial_dest/local.RECEIPT,incomplete)
        return verify.replay(root,doc,anchors,partial_dest,time.monotonic()+5)
    assert reopen_partial()[1]["frames"]==0
    stock = partial_dest/"stock"
    session = incomplete["capture"]["sessions"][0]
    old = session["package_sha256"]
    wrong = local.sha(root/"pair/selected/scene.nwp")
    for filename in ("events.json","stdout.jsonl","stats.json"):
        path = stock/filename
        path.write_bytes(path.read_bytes().replace(old.encode(),wrong.encode()))
    session["package_sha256"]=session["events"][0]["package_sha256"]=wrong
    session["stats_sha256"] = local.sha(stock/"stats.json")
    with pytest.raises(ValueError,match="unverified hardware events"):
        reopen_partial()
    # Same adapter, command, stdout and hashes cannot prove a fresh post-playback launch.
    def reject_probe_transplant():
        record["files"]=local.files(dest,local.RECEIPT,time.monotonic()+2)
        local.save(dest/local.RECEIPT,record)
        with pytest.raises(ValueError,match="probe outside its phase or out of sequence"):
            verify.replay(root,doc,anchors,dest,time.monotonic()+5)
    (dest/"final").rename(tmp_path/"original-final")
    shutil.copytree(dest/"luid",dest/"final")
    assert local.read(dest/"final/launch.json")["end_qpc_ms"] < record["phases"][-1]["start_qpc_ms"]
    reject_probe_transplant()
    shutil.rmtree(dest/"final")
    (tmp_path/"original-final").rename(dest/"final")
    # An index probe overlapping inventory is still inside the correct phase.
    index = dest/"index/launch.json"
    original = local.read(index)
    donor = local.read(dest/"inventory/launch.json")
    local.save(index,dict(original,**{k:donor[k] for k in ("elapsed_ms","start_qpc_ms","end_qpc_ms")}))
    reject_probe_transplant()
    local.save(index,original)
    stats = dest/"selected/stats.json"
    local.save(stats,dict(local.read(stats),fence_retired=False))
    record["capture"]["sessions"][1]["stats_sha256"] = local.sha(stats)
    record["files"]=local.files(dest,local.RECEIPT,time.monotonic()+2)
    local.save(dest/local.RECEIPT,record)
    with pytest.raises(ValueError,match="statistics"):
        verify.replay(root,doc,anchors,dest,time.monotonic()+5)



def test_candidate_fhd_receiver_binds_exact_sources_roles_and_all_four_films(tmp_path,monkeypatch):
    import release_sample_delivery
    ctx = dict(CTX,plan_id="a"*64)
    candidate = dict(role=delivery.service.LOCAL_PR_ROLE,pr="228",source_ref="refs/heads/topic",base="b"*40)
    targets = [dict(id="sample."+slug,slug=slug,kind="sample",shipping_role=delivery.production.FILM_ROLE,
                    variant_roles=["common"],inputs={"graph":dict(name="graph.nwgraph",blob="3"*40,role="graph")})
               for slug in local.SLUGS]
    cfg = {"fixture":"toolchain"}
    monkeypatch.setattr(delivery,"candidate_targets",lambda ctx:targets)
    monkeypatch.setattr(release_sample_delivery,"toolchain",lambda *a:cfg)
    seen = []
    def verify_sources(repo,target,folder):
        assert (folder/"source/graph.nwgraph").read_bytes()==target["id"].encode()
    def verify_facts(facts,*args):
        assert facts=={"fixture":True}
    def verify_film(target,folder,profile,row,**kwargs):
        assert profile==delivery.production.PROFILES[0] and row=={"fixture":True}
        seen.append(target["id"])
    monkeypatch.setattr(delivery.production,"verify_sources",verify_sources)
    monkeypatch.setattr(delivery.production,"verify_build_facts",verify_facts)
    monkeypatch.setattr(delivery.production,"verify_film",verify_film)
    monkeypatch.setattr(delivery,"demo_row",lambda dest,slug,target:{"target":target["id"]})
    for slug,target in zip(local.SLUGS,targets,strict=True):
        folder = tmp_path/slug
        (folder/"source").mkdir(parents=True)
        (folder/"source/graph.nwgraph").write_bytes(target["id"].encode())
        for name in delivery.ATTACHMENTS:
            if name==delivery.production.RECEIPT:
                continue
            path = folder/name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(name.encode())
        receipt = dict(delivery.candidate_receipt(ctx,candidate,target,cfg),
                       profiles={"FHD":{"fixture":True}},build_facts={"fixture":True},
                       files=delivery.production.inventory(folder))
        local.save(folder/delivery.production.RECEIPT,receipt)
    def reopen():
        seen.clear()
        return delivery.verify_candidate_films(ctx,candidate,tmp_path,time.monotonic()+10)
    assert reopen()=={"production":candidate,"demos":[{"target":t["id"]} for t in targets]}
    assert seen==[t["id"] for t in targets]
    path = tmp_path/local.SLUGS[0]/delivery.production.RECEIPT
    original = local.read(path)
    for changes in (dict(candidate=dict(candidate,base="c"*40)),dict(role=delivery.production.ROLE),
                    dict(source="f"*40),dict(profiles={"QHD":{}}),dict(attempt="2")):
        local.save(path,dict(original,**changes))
        with pytest.raises(ValueError):
            reopen()
    local.save(path,original)
    foreign = path.parent/"FHD/foreign.exe"
    foreign.write_bytes(b"foreign")
    local.save(path,dict(original,files=delivery.production.inventory(path.parent,excluded=(delivery.production.RECEIPT,))))
    with pytest.raises(ValueError,match="open or changed candidate film"):
        reopen()
