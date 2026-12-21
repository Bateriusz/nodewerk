"""Portable service and original-byte custody controls for the manual handoff only."""
from contextvars import ContextVar
from copy import deepcopy
from io import BytesIO
from pathlib import Path
import json
import sys
from threading import Event, Lock
import time
from types import SimpleNamespace
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"tools"),str(ROOT/"tools/ci")]
from ci import film_local_delivery as delivery
import film_local_receive as verify
import film_local as local
from test_film_local_device import ROW, PEER, inventory

CTX = dict(source="1"*40,tree="2"*40,repository=delivery.REPOSITORY,run="100",attempt="1")
IDENTITY = ("200","2")


def _neutral_calibration(root, monkeypatch):
    raw = b"neutral historical source\n"
    source = local.source
    monkeypatch.setattr(source, "ROOT", root)
    monkeypatch.setattr(source, "CALIBRATION", "fixtures/control.nwgraph")
    monkeypatch.setattr(source, "CALIBRATION_BYTES", len(raw))
    monkeypatch.setattr(source, "CALIBRATION_SHA", local.shared.digest(raw))
    monkeypatch.setattr(source, "CALIBRATION_BLOB",
                        delivery.hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest())
    path = root / source.CALIBRATION
    path.parent.mkdir(parents=True)
    path.write_bytes(raw)
    return source, path, raw


def test_film_local_calibration_keeps_closed_source_and_current_film_authority(tmp_path, monkeypatch):
    import common_reader_transfer
    import focused_native_setup
    import nw45_point_shadow_native as gallery

    source, path, raw = _neutral_calibration(tmp_path, monkeypatch)
    assert source.calibration_source() == raw
    for wrong in (raw[:-1], raw + b"x", b"x" + raw[1:]):
        path.write_bytes(wrong)
        with pytest.raises(ValueError, match="calibration"):
            source.calibration_source()
    path.unlink()
    with pytest.raises(FileNotFoundError):
        source.calibration_source()
    path.write_bytes(raw)
    hard_link = tmp_path / "hard-link.nwgraph"
    hard_link.hardlink_to(path)
    with pytest.raises(ValueError, match="linked or nonregular"):
        source.calibration_source()
    hard_link.unlink()
    assert source.calibration_source() == raw
    original_fstat = source.os.fstat
    with monkeypatch.context() as section:
        def linked_after_open(descriptor):
            info = original_fstat(descriptor)
            return SimpleNamespace(st_mode=info.st_mode, st_nlink=2, st_size=info.st_size,
                                   st_dev=info.st_dev, st_ino=info.st_ino)
        section.setattr(source.os, "fstat", linked_after_open)
        with pytest.raises(ValueError, match="calibration file changed"):
            source.calibration_source()
    with monkeypatch.context() as section:
        section.setattr(source, "CALIBRATION_BLOB", "0" * 40)
        with pytest.raises(ValueError, match="calibration bytes"):
            source.calibration_source()
    if sys.platform != "win32":
        original = path.with_suffix(".original")
        path.rename(original)
        path.symlink_to(original)
        with pytest.raises(ValueError, match="linked or nonregular"):
            source.calibration_source()
        path.unlink()
        original.rename(path)
        alias = tmp_path / "alias"
        alias.symlink_to(path.parent, target_is_directory=True)
        with monkeypatch.context() as section:
            section.setattr(source, "ROOT", alias)
            section.setattr(source, "CALIBRATION", path.name)
            with pytest.raises(ValueError, match="linked or nonregular"):
                source.calibration_source()
    # Exercise Windows reparse attributes without requiring junction privileges.
    original_lstat = Path.lstat
    with monkeypatch.context() as section:
        section.setattr(Path, "lstat", lambda member: SimpleNamespace(st_mode=0o100644,
                        st_file_attributes=0x400) if member == path else original_lstat(member))
        with pytest.raises(ValueError, match="linked or nonregular"):
            source.calibration_source()

    monkeypatch.setattr(gallery, "ROOT", tmp_path)
    live = tmp_path / source.SOURCE
    live.parent.mkdir(parents=True)
    live.write_bytes(b"neutral current film")
    assert gallery.pair_source({}) == gallery.pair_source({"source_mode": "live"}) == live.read_bytes()
    assert gallery.pair_source({"source_mode": source.CALIBRATION_MODE}) == raw
    for mode in (None, False, 1, [], {}, "", "unknown"):
        with pytest.raises(ValueError, match="source mode"):
            gallery.pair_source({"source_mode": mode})

    rows = {"ls-files": f"100644 {source.CALIBRATION_BLOB} 0\t{source.CALIBRATION}",
            "ls-tree": f"100644 blob {source.CALIBRATION_BLOB}\t{source.CALIBRATION}"}
    queries = []
    def query(*args):
        queries.append(args)
        assert args == (("ls-files", "--stage", "--", source.CALIBRATION) if args[0] == "ls-files"
                        else ("ls-tree", "HEAD", "--", source.CALIBRATION))
        return rows[args[0]]
    assert delivery.calibration_preflight(query) == source.calibration_identity()
    assert len(queries) == 2
    for key in rows:
        original = rows[key]
        for wrong in ("", original.replace(source.CALIBRATION_BLOB, "0" * 40), original + "\nextra"):
            rows[key] = wrong
            with pytest.raises(ValueError, match="fixed tracked object"):
                delivery.calibration_preflight(query)
        rows[key] = original
    roster = {source.SOURCE: "1" * 40, source.CALIBRATION: source.CALIBRATION_BLOB}
    monkeypatch.setattr(focused_native_setup, "tracked_inputs", lambda _: list(roster))
    monkeypatch.setattr(common_reader_transfer, "source_objects", lambda names: dict(roster))
    assert delivery.calibration_build_objects() == roster
    for name in tuple(roster):
        value = roster.pop(name)
        with pytest.raises(ValueError, match="missing gallery build source"):
            delivery.calibration_build_objects()
        roster[name] = value
    roster[source.CALIBRATION] = "0" * 40
    with pytest.raises(ValueError, match="calibration object"):
        delivery.calibration_build_objects()

    def expensive(*args, **kwargs):
        pytest.fail("expensive work preceded the fixed-source refusal")
    path.write_bytes(raw + b"x")
    monkeypatch.setattr(local.native, "toolchain", expensive)
    with pytest.raises(ValueError, match="calibration"):
        delivery.build_tools(tmp_path, CTX["source"], time.monotonic() + 480)
    authority = tmp_path / "candidate-authority"
    authority.mkdir()
    request = authority / "request.json"
    delivery.save(request, dict(context=CTX, candidate={}, deadline=time.monotonic() + 20))
    monkeypatch.setattr(delivery, "candidate_source_roster", lambda *args: {})
    monkeypatch.setattr(delivery, "require_candidate_worker", lambda *args: None)
    monkeypatch.setattr(delivery, "candidate_targets", expensive)
    with pytest.raises(ValueError, match="calibration"):
        delivery.candidate_authority_worker(request)
    # The independent preparation child reopens its own fixed source before tools/compile.
    monkeypatch.setattr(gallery.native, "_command_deadline", gallery.native._command_deadline)
    monkeypatch.setattr(gallery.guard, "verify_tools", expensive)
    delivery.save(request, dict(output=str(tmp_path), tools={}, deadline=time.monotonic() + 20,
                                source_mode=source.CALIBRATION_MODE))
    with pytest.raises(ValueError, match="calibration"):
        gallery.prepare_pair(request)
    assert live.read_bytes() == b"neutral current film"


def test_film_local_calibration_receivers_keep_offline_and_checkout_authority(tmp_path, monkeypatch):
    import common_reader_transfer
    import focused_native_setup

    source, fixture, raw = _neutral_calibration(tmp_path / "checkout", monkeypatch)
    packet = tmp_path / "packet"
    (packet / "pair").mkdir(parents=True)
    (packet / "provenance").mkdir()
    staged = packet / "pair/end-gallery.nwgraph"
    staged.write_bytes(raw)
    for arm in local.pixels.ARMS:
        directory = packet / "pair" / arm
        directory.mkdir()
        (directory / "scene.nwp").write_bytes(arm.encode())
    demos = [dict(target="sample." + slug, source_blob=str(i + 1) * 40) for i, slug in enumerate(local.SLUGS)]
    monkeypatch.setattr(local.nwp, "decode_package", lambda raw: object())
    def demo(directory, slug, blob):
        expected = demos[local.SLUGS.index(slug)]
        local.need(directory == packet / "production" / slug and blob == expected["source_blob"], "wrong neutral film")
        return dict(expected)
    monkeypatch.setattr(local, "demo", demo)
    facts = dict(calibration=source.calibration_identity(), objects={source.CALIBRATION:source.CALIBRATION_BLOB})
    base = dict(CTX, schema=local.SCHEMA, role="offline-handoff", plan_id="a" * 64, workflow=delivery.WORKFLOW,
                production={"neutral":True}, pair=local.PAIR, demos=demos)
    def sealed(facts=facts, doc=base):
        local.save(packet / "provenance/build.json", facts)
        local.save(packet / local.INDEX, dict(doc, build=local.sha(packet / "provenance/build.json"),
                   files=local.files(packet, local.INDEX, time.monotonic() + 5)))
        return local.sha(packet / local.INDEX)
    def forbidden(*args, **kwargs):
        pytest.fail("offline packet verification consulted a checkout or Git")
    with monkeypatch.context() as offline:
        offline.setattr(source, "calibration_source", forbidden)
        offline.setattr(local.native, "git", forbidden)
        assert local.verify(packet, sealed(), time.monotonic() + 5)["demos"] == demos
        for mutate in (
            lambda row: row.pop("calibration"),
            lambda row: row["calibration"].update(role="current-film"),
            lambda row: row["calibration"].update(revision="0" * 40),
            lambda row: row["calibration"].update(extra=True),
            lambda row: row["calibration"].update(bytes=True),
            lambda row: row["objects"].clear(),
            lambda row: row["objects"].update({source.CALIBRATION:"0" * 40}),
        ):
            changed = deepcopy(facts)
            mutate(changed)
            with pytest.raises(ValueError, match="calibration"):
                local.verify(packet, sealed(changed), time.monotonic() + 5)
        for wrong in (raw[:-1], raw + b"x", b"x" + raw[1:]):
            staged.write_bytes(wrong)
            with pytest.raises(ValueError, match="calibration bytes"):
                local.verify(packet, sealed(), time.monotonic() + 5)
        staged.write_bytes(raw)
        hard_link = tmp_path / "packet-source-alias"
        hard_link.hardlink_to(staged)
        with pytest.raises(ValueError, match="linked historical gallery calibration"):
            local.verify(packet, sealed(), time.monotonic() + 5)
        hard_link.unlink()
        foreign = deepcopy(base)
        foreign["demos"][0]["source_blob"] = "0" * 40
        with pytest.raises(ValueError, match="wrong neutral film"):
            local.verify(packet, sealed(doc=foreign), time.monotonic() + 5)

    # The hosted receiver additionally requires the real checkout and complete object roster.
    roster = {source.SOURCE:"1" * 40, source.CALIBRATION:source.CALIBRATION_BLOB}
    monkeypatch.setattr(focused_native_setup, "tracked_inputs", lambda _: list(roster))
    monkeypatch.setattr(common_reader_transfer, "source_objects", lambda _: dict(roster))
    build = dict.fromkeys(("release", "bootstrap", "tools", "helper", "headers", "overlay", "slots", "cpus", "ram",
                          "available", "setup_seconds", "observer_seconds", "transfer_seconds", "imports", "python"))
    build.update(calibration=source.calibration_identity(), objects=dict(roster))
    class RemainingBuildChecks(Exception):
        pass
    def imports(*args):
        raise RemainingBuildChecks("fixed-source checks passed; unrelated native build checks remain hosted")
    monkeypatch.setattr(delivery, "imports", imports)
    with pytest.raises(RemainingBuildChecks):
        delivery.verify_build(packet, build, time.monotonic() + 5)
    for changed in (dict(build, calibration={}), dict(build, objects={})):
        with pytest.raises(ValueError, match="calibration"):
            delivery.verify_build(packet, changed, time.monotonic() + 5)
    fixture.write_bytes(raw + b"x")
    with pytest.raises(ValueError, match="calibration"):
        delivery.verify_build(packet, build, time.monotonic() + 5)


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
    with delivery.handoff_scratch(True, retain_success=True) as candidate:
        (candidate / "retired").touch()
    assert (candidate / "retired").is_file()


def _candidate_control(tmp_path, monkeypatch, *, slots=3):
    """Tiny synthetic transfer members; no production graph/compiler/native work."""
    import independent_builds
    import product_plan as pp
    import release_sample_delivery
    from ci import release_inputs

    tmp_path.mkdir(exist_ok=True)
    inputs, scratch = tmp_path / "inputs", tmp_path / "scratch"
    inputs.mkdir(); scratch.mkdir()
    selection = {"pr": "228", "source_ref": "refs/heads/topic", "targets": ["sample." + slug for slug in local.SLUGS]}
    candidate = dict(pr=selection["pr"], source_ref=selection["source_ref"], role=delivery.service.LOCAL_PR_ROLE, base="b" * 40)
    plan = dict(revision=CTX["source"], tree=CTX["tree"], id="a" * 64,
                delivery="film-local", film_local=selection)
    for key, value in dict(GITHUB_REPOSITORY=delivery.REPOSITORY, GITHUB_RUN_ID="100", GITHUB_RUN_ATTEMPT="1",
                           GITHUB_ACTIONS="true", GITHUB_EVENT_NAME="workflow_dispatch", GITHUB_REF=selection["source_ref"],
                           GITHUB_SHA=CTX["source"], PLAN=json.dumps(plan)).items():
        monkeypatch.setenv(key, value)
    ctx = delivery.context(plan)
    original = {"context": ctx, "binding": {"production": candidate}, "seconds": 1}
    delivery.save(inputs / "inputs.json", original)
    blobs, targets = {}, []
    for slug in local.SLUGS:
        raw = ("small editable source for " + slug).encode()
        oid = delivery.production.blob(raw)
        blobs[oid] = raw
        targets.append(dict(id="sample." + slug, slug=slug, kind="sample", shipping_role=delivery.production.FILM_ROLE,
            variant_roles=["common"], end=12000, score_sha256=delivery.shared.digest(b"neutral compiled score"),
            inputs={"samples/" + slug + "/" + slug + ".nwgraph": {"name": slug + ".nwgraph", "role": "graph", "blob": oid}}))
    dxc = tmp_path / "dxc.exe"
    dxc.write_bytes(b"bounded unexecuted tool identity")
    cfg = {"fixture": "pinned setup identity"}
    facts = {"tools": {"NW_DXC_EXECUTABLE": delivery.sha(dxc)}, "effective": {"fixture": "release"}}
    predecessor, authenticated = [], []
    worker = ContextVar("candidate-control-worker", default=None)
    strict = {"owned": False}

    def command_boundary():
        if strict["owned"]:
            assert worker.get() is not None, "command-bearing authority reached in the parent"

    def owned(function, *args, env):
        token = worker.set(env)
        try:
            return function(*args)
        finally:
            worker.reset(token)

    def check_plan(actual):
        # The existing product_plan tests own independent runner-event/Git
        # reconstruction. Here it is a bounded fixture authority, never a flag.
        command_boundary()
        assert actual == plan
        authenticated.append(actual["id"])

    def calibration_preflight(query):
        # Source predicates are owned by the dedicated neutral calibration controls.
        # This scheduling fixture must remain independent of authored files and Git.
        command_boundary()
        return {"fixture": "synthetic historical calibration"}

    def git(root, *args):
        command_boundary()
        assert root == ROOT
        if args[:2] == ("merge-base", "--is-ancestor"):
            delivery.need(args == ("merge-base", "--is-ancestor", candidate["base"], ctx["source"]),
                          "foreign candidate ancestor")
            return b""
        assert args[:2] == ("cat-file", "blob")
        return blobs[args[2]]

    def transfer(args, *, ceiling, deadline, sink):
        command_boundary()
        delivery.worker_deadline(deadline)
        if args[:2] == ["ls-tree", "-rlz"]:
            delivery.need(args[2] == ctx["source"], "foreign metadata source")
            data = b"".join(f"100644 blob {entry['blob']} {len(blobs[entry['blob']])}\t{path}\0".encode()
                for target in targets for path, entry in target["inputs"].items()
                if any(path.startswith(prefix + "/") for prefix in args[4:]))
        else:
            assert args[:2] == ["cat-file", "blob"]
            data = blobs[args[2]]
        count = 0
        for offset in range(0, len(data), 1 << 20):
            chunk = data[offset:offset + (1 << 20)]
            delivery.need(count + len(chunk) <= ceiling, "candidate Git transfer exceeds byte bound")
            sink(chunk); count += len(chunk)
        return count

    original_environment = delivery.candidate_worker_environment
    def environment(folder, row):
        env = worker.get()
        if env is None:
            return original_environment(folder, row)
        assert env["NW_CI_CPU_SLOTS"] == env["CMAKE_BUILD_PARALLEL_LEVEL"] == env["CTEST_PARALLEL_LEVEL"] == str(row["slots"])
        assert env["TMP"] == env["TEMP"] == env["TMPDIR"] == str(folder / "tmp")
        assert env["NW_CI_SHARED_DIGEST_SOURCE"] == row["context"]["source"]
        assert env["NW_CI_SHARED_DIGEST_SHA256"] == row["helper_sha256"]

    def registered(ctx, slugs=local.SLUGS, *, deadline=None):
        command_boundary()
        return [next(t for t in targets if t["slug"] == slug) for slug in slugs]

    def toolchain(*unused):
        command_boundary()
        return cfg

    def verify_facts(value, *unused):
        command_boundary()
        delivery.need(value == facts, "wrong facts")

    def helper(root, bounds, source, *, parent):
        assert root == scratch and bounds == (120, 20) and source == ctx["source"]
        predecessor.append(source)
        folder = scratch / "nw02-predecessor"
        folder.mkdir()
        path = folder / "nw_graph_cli.exe"
        path.write_bytes(b"immutable unexecuted semantic helper")
        return {"NW_CI_SHARED_DIGEST_HELPER": str(path), "NW_CI_SHARED_DIGEST_SHA256": delivery.sha(path),
                "NW_CI_SHARED_DIGEST_SOURCE": source}

    monkeypatch.setattr(delivery, "INPUT", inputs)
    monkeypatch.setattr(delivery, "PACKET", tmp_path / "packet")
    monkeypatch.setattr(delivery.sys, "platform", "win32")
    monkeypatch.setattr(pp, "check", check_plan)
    monkeypatch.setattr(delivery.production, "git", git)
    monkeypatch.setattr(delivery, "candidate_git_stream", transfer)
    monkeypatch.setattr(delivery, "calibration_preflight", calibration_preflight)
    monkeypatch.setattr(delivery, "candidate_worker_environment", environment)
    monkeypatch.setattr(delivery, "candidate_targets", registered)
    monkeypatch.setattr(delivery.shutil, "which", lambda _: str(dxc))
    monkeypatch.setattr(release_sample_delivery, "toolchain", toolchain)
    monkeypatch.setattr(release_inputs, "configuration", lambda _: facts)
    monkeypatch.setattr(delivery.production, "verify_build_facts", verify_facts)
    monkeypatch.setattr(delivery.production, "pe_imports", lambda _: ["kernel32.dll"])
    monkeypatch.setattr(delivery, "demo_row", lambda out, slug, target:
                        {"target": target["id"], "slug": slug, "receipt": delivery.sha(out / "receipt.json")})
    monkeypatch.setattr(delivery.runner_budget, "hosted_build_slots", lambda: slots)
    monkeypatch.setattr(independent_builds, "prepare_shared_digest_for_checkout", helper)
    return SimpleNamespace(inputs=inputs, scratch=scratch, ctx=ctx, candidate=candidate, selection=selection,
                           original=original, targets=targets, blobs=blobs, helper=helper, predecessor=predecessor,
                           authenticated=authenticated, facts=facts, dxc=dxc, owned=owned, worker=worker, strict=strict,
                           transfer=transfer)


def _candidate_prepared(state, request):
    folder = request.parent
    row = delivery.read(request)
    target = next(t for t in state.targets if t["id"] == row["target"])
    out = state.inputs / "production" / folder.name
    out.mkdir(parents=True)
    roster = delivery.candidate_source_roster(state.ctx, (folder.name,), row["deadline"])[folder.name]
    delivery.stage_candidate_sources(target, out, roster, row["deadline"])
    prepared = folder / "prepared"
    prepared.mkdir()
    package = b"synthetic transfer bytes for " + folder.name.encode()
    meta = dict(delivery_state="whole-film-package", package_file="film.nwp", source=folder.name + ".nwgraph",
                target=folder.name, render_profile="1080p", render_extent=[1920, 1080],
                package_bytes=len(package), package_sha256=delivery.shared.digest(package),
                score_sha256=target["score_sha256"], score_end=12000, presentation_end=12000,
                clip_count=1, title_count=0, executable_bytes=0)
    for name, raw in {"film.nwp": package, "film_assets.h": b"neutral header", "film_assets.rc": b"neutral resource",
                      "film_profile_stats.json": b"{}", "composition.json": delivery.production.encode(meta)}.items():
        (prepared / name).write_bytes(raw)
    record, _ = delivery.candidate_preparation(request)
    delivery.save(folder / "prepared-result.json", record)
    assert not (folder / "prepared-receipt.json").exists()
    return record


def _candidate_linked(state, request):
    folder = request.parent
    player = folder / "FHD/nodewerk-player.exe"
    player.parent.mkdir()
    player.write_bytes(b"synthetic unexecuted PE fixture " + folder.name.encode())
    assets = player.with_suffix(".export")
    delivery.shutil.copytree(folder / "prepared", assets)
    meta = delivery.read(assets / "composition.json")
    delivery.save(assets / "composition.json", dict(meta, delivery_state="whole-film-executable",
                  executable_bytes=player.stat().st_size, executable_sha256=delivery.sha(player), native_assets_verified=True))
    delivery.save(folder / "link-result.json", {"request": delivery.sha(request), "facts": state.facts,
                                               "player": delivery.sha(player)})


def _candidate_requested(state, monkeypatch):
    env = state.helper(state.scratch, (120, 20), state.ctx["source"], parent=None)
    folder = state.scratch / local.SLUGS[0]
    folder.mkdir()
    for name in ("tmp", "shader-cache"):
        (folder / name).mkdir()
    delivery.shutil.copyfile(Path(env["NW_CI_SHARED_DIGEST_HELPER"]), folder / "nw_graph_cli.exe")
    row = dict(context=state.ctx, candidate=state.candidate, target="sample." + folder.name,
               profile=delivery.production.PROFILES[0], helper_sha256=env["NW_CI_SHARED_DIGEST_SHA256"], slots=1,
               deadline=time.monotonic() + 60, prepare_deadline=time.monotonic() + 40)
    request = folder / "request.json"
    delivery.save(request, row)
    for key, value in dict(env, NW_CI_CPU_SLOTS="1", CMAKE_BUILD_PARALLEL_LEVEL="1", CTEST_PARALLEL_LEVEL="1",
                           TMP=str(folder / "tmp"), TEMP=str(folder / "tmp"), TMPDIR=str(folder / "tmp")).items():
        monkeypatch.setenv(key, value)
    return request


def _candidate_sealed(state, monkeypatch):
    request = _candidate_requested(state, monkeypatch)
    folder, row = request.parent, delivery.read(request)
    record = _candidate_prepared(state, request)
    delivery.save(folder / "prepared-receipt.json", dict(state="owned-preparation-retired", preparation=record))
    link = folder / "link-request.json"
    delivery.save(link, dict(preparation=delivery.sha(request), receipt=delivery.sha(folder / "prepared-receipt.json"),
                             deadline=row["deadline"]))
    return link, record


def _candidate_gate_args(state, request):
    folder = request.parent
    player = folder / "FHD/nodewerk-player.exe"
    return dict(graph=state.inputs / "production" / folder.name / "source" / (folder.name + ".nwgraph"),
                prepared=folder / "prepared", output=player, assets=player.with_suffix(".export"),
                build=state.scratch / "shared-film-build", options=delivery.candidate_export_options())


def _retired():
    return delivery.runner_budget.bounded_build.Result("succeeded", 0, None, (), True, True, b"")


def _candidate_job(state, args, env):
    """Run the actual worker boundary inside the bounded-command adapter."""
    handlers = {"candidate-authority": delivery.candidate_authority_worker,
                "prepare-candidate": lambda request: _candidate_prepared(state, request),
                "receive-prepared": delivery.receive_prepared_worker,
                "link-candidate": lambda request: _candidate_linked(state, request),
                "receive-link": delivery.receive_link_worker}
    state.owned(handlers[args[3]], Path(args[-1]), env=env)


class _ObservedLease:
    def __init__(self):
        self.lock = Lock()
        self.queued = Event()
        self.on_release = lambda: None

    def acquire(self, *, timeout):
        if self.lock.locked():
            self.queued.set()
        return self.lock.acquire(timeout=timeout)

    def release(self):
        self.on_release()
        self.lock.release()


def test_owned_film_local_fhd_reuses_the_build_only_after_retirement(tmp_path, monkeypatch, capsys):
    state = _candidate_control(tmp_path, monkeypatch)
    state.strict["owned"] = True
    lease = _ObservedLease()
    monkeypatch.setattr(delivery, "Lock", lambda: lease)
    second_preparing, first_link, second_prepared = Event(), Event(), Event()
    active, max_active, quotas, temp_roots, links, received = [], [], {}, set(), [], []
    guard = Lock()
    end = time.monotonic() + 120
    original_receiver = delivery.receive_candidate_link

    def run(name, args, *, cwd, env, family, window):
        assert cwd == ROOT and 0 < window.work_end - time.monotonic() <= 100
        assert window.cleanup_reserve == 20 and window.effective_hard_end <= end
        request = Path(args[-1]); slug = request.parent.name
        assert args[1:3] == ["-u", str(Path(delivery.__file__))]
        if name == "film-local/candidate-authority":
            assert args[3] == "candidate-authority" and not state.predecessor
            assert 0 < window.work_end - time.monotonic() <= delivery.AUTHORITY_SECONDS
            _candidate_job(state, args, env)
            return _retired()
        assert env["NW_CI_CPU_SLOTS"] == env["CMAKE_BUILD_PARALLEL_LEVEL"] == env["CTEST_PARALLEL_LEVEL"] == "1"
        assert env["TMP"] == env["TEMP"] == env["TMPDIR"] == str(request.parent / "tmp")
        assert (request.parent / "shader-cache").is_dir()
        assert delivery.sha(request.parent / "nw_graph_cli.exe") == env["NW_CI_SHARED_DIGEST_SHA256"]
        with guard:
            active.append(name); max_active.append(len(active)); quotas[name] = int(env["NW_CI_CPU_SLOTS"])
            temp_roots.add(env["TMP"])
            assert sum(quotas[n] for n in active) <= 3
        try:
            if name.endswith("/prepare"):
                assert args[3] == "prepare-candidate"
                assert window.work_end == delivery.read(request)["prepare_deadline"] - delivery.PREPARE_RECEIVE_SECONDS
                if slug == local.SLUGS[0]:
                    assert second_preparing.wait(2)
                elif slug == local.SLUGS[1]:
                    second_preparing.set()
                    assert first_link.wait(2)  # No global preparation barrier.
                else:
                    assert first_link.wait(2)
                _candidate_job(state, args, env)
                if slug == local.SLUGS[1]:
                    second_prepared.set()
            elif name.endswith("/receive-prepared"):
                assert 0 < window.work_end - time.monotonic() <= delivery.PREPARE_RECEIVE_SECONDS
                assert window.work_end <= delivery.read(request)["prepare_deadline"]
                _candidate_job(state, args, env)
            elif name.endswith("/link"):
                assert args[3] == "link-candidate" and lease.lock.locked()
                assert all(not n.endswith("/link") for n in active if n != name)
                if not links:
                    assert slug == local.SLUGS[0] and second_preparing.is_set() and not second_prepared.is_set()
                    first_link.set()
                    assert second_prepared.wait(2)
                else:
                    assert len(received) == len(links)
                links.append(slug)
                _candidate_job(state, args, env)
            else:
                assert name.endswith("/receive-link") and lease.lock.locked()
                row = delivery.read(request)
                assert request.name == "receive-link-request.json"
                assert row["link"] == delivery.sha(request.parent / "link-request.json")
                assert window.work_end == row["deadline"] <= end - delivery.NATIVE_RETIRE_SECONDS
                assert 0 < window.work_end - time.monotonic() <= delivery.LINK_RECEIVE_SECONDS
                _candidate_job(state, args, env)
            return _retired()
        finally:
            with guard:
                active.remove(name)

    def receive(request, *args):
        assert lease.lock.locked() and not any(n.endswith("/link") for n in active)
        if not received:
            assert lease.queued.wait(2)  # A contender exists during reception.
        result = original_receiver(request, *args)
        received.append(request.parent.name)
        return result

    monkeypatch.setattr(delivery.runner_budget.bounded_build, "run_command", run)
    monkeypatch.setattr(delivery, "receive_candidate_link", receive)
    delivery.build_candidate_films(state.ctx, state.selection, state.scratch, end)
    actual = delivery.read(state.inputs / "inputs.json")
    assert len(state.predecessor) == 1 and len(links) == len(received) == 4 and len(temp_roots) == 4
    assert max(max_active) >= 2 and state.authenticated
    assert [r["slug"] for r in actual["binding"]["demos"]] == list(local.SLUGS)
    assert set(actual) == {"context", "binding", "seconds", "files"}
    assert all((state.inputs / "production" / slug / "receipt.json").is_file() for slug in local.SLUGS)
    grants = [dict(field.split("=", 1) for field in line.split()[3:])
              for line in capsys.readouterr().out.splitlines() if line.startswith("LEASE CI ")]
    assert [(row["kind"], row["allowance"]) for row in grants] == [("cold", "300s")] + [("warm", "240s")] * 3


def test_candidate_pool_latches_receiving_failure_before_queued_writer(tmp_path, monkeypatch):
    for mode in ("receiving", "post-link-mutation", "unretired-link", "late-link"):
        with monkeypatch.context() as patch:
            state = _candidate_control(tmp_path / mode, patch, slots=2)
            state.strict["owned"] = True
            lease = _ObservedLease()
            patch.setattr(delivery, "Lock", lambda: lease)
            first_link, peer_prepared = Event(), Event()
            calls, released, family_seen = [], [], []
            receiver = delivery.receive_candidate_link
            sampled = ContextVar("native-retirement-clock", default=None)
            native_owner = delivery.native_owner

            def clock():
                now = sampled.get()
                return time.monotonic() if now is None else now

            patch.setattr(delivery, "native_owner", lambda end: native_owner(end, clock=clock))

            def receive(request, *args):
                assert lease.queued.wait(2) and lease.lock.locked()
                if mode == "receiving":
                    raise ValueError("original post-link receiving failure")
                return receiver(request, *args)

            def run(name, args, *, cwd, env, family, window):
                request = Path(args[-1]); slug = request.parent.name
                if name == "film-local/candidate-authority":
                    _candidate_job(state, args, env)
                    return _retired()
                family_seen.append(family)
                if name.endswith("/prepare"):
                    if slug != local.SLUGS[0]:
                        assert first_link.wait(2)
                    _candidate_job(state, args, env)
                    if slug != local.SLUGS[0]:
                        peer_prepared.set()
                    return _retired()
                if name.endswith(("/receive-prepared", "/receive-link")):
                    _candidate_job(state, args, env)
                    return _retired()
                assert name.endswith("/link") and lease.lock.locked()
                calls.append(slug)
                first_link.set()
                assert peer_prepared.wait(2) and lease.queued.wait(2)
                if mode == "unretired-link":
                    fault = family.fail(name, "descendants-after-exit", "live descendant after exit zero")
                    return delivery.runner_budget.bounded_build.Result("failed", 0, fault, (), False, True, b"")
                _candidate_job(state, args, env)
                if mode == "post-link-mutation":
                    (request.parent / "prepared/film_assets.h").write_bytes(b"changed after link child exit")
                if mode == "late-link":
                    result = _retire_candidate_child(name, args, cwd, env, family, window, sampled.set, offset=0.25)
                    assert result.status == "succeeded" and result.safe_to_release
                    return result
                return _retired()

            def releasing():
                # This runs BEFORE the mutex unlocks, with a real queued peer.
                assert lease.lock.locked() and lease.queued.is_set()
                assert family_seen[0].first_fault is not None
                released.append(family_seen[0].first_fault)

            lease.on_release = releasing
            patch.setattr(delivery.runner_budget.bounded_build, "run_command", run)
            patch.setattr(delivery, "receive_candidate_link", receive)
            with pytest.raises(RuntimeError, match="original post-link|preparation result|live descendant|retirement reached candidate phase deadline"):
                delivery.build_candidate_films(state.ctx, state.selection, state.scratch, time.monotonic() + 120)
            assert calls == [local.SLUGS[0]] and released and all(f is released[0] for f in released)
            assert len({id(f) for f in family_seen}) == 1
            assert delivery.read(state.inputs / "inputs.json") == state.original
            assert not any((state.inputs / "production" / slug / "receipt.json").exists() for slug in local.SLUGS)


def test_candidate_pool_prepare_failure_and_lease_deadline_never_publish(tmp_path, monkeypatch):
    for mode in ("prepare-failure", "unretired-prepare", "lease-deadline"):
        with monkeypatch.context() as patch:
            state = _candidate_control(tmp_path / mode, patch, slots=1)
            state.strict["owned"] = True
            seen, owners = [], []
            original_owner = delivery.native_owner
            def owner(end):
                value = original_owner(end)
                owners.append(value)
                return value
            patch.setattr(delivery, "native_owner", owner)
            if mode == "lease-deadline":
                class Busy:
                    def acquire(self, *, timeout):
                        assert 0 < timeout <= .1
                        owners[0].clock = lambda: owners[0].work_end + 1
                        return False
                    def release(self):
                        pytest.fail("a lease that was never acquired cannot be released")
                patch.setattr(delivery, "Lock", Busy)

            def run(name, args, *, cwd, env, family, window):
                if name == "film-local/candidate-authority" or name.endswith("/receive-prepared"):
                    _candidate_job(state, args, env)
                    return _retired()
                seen.append(name)
                assert name.endswith("/prepare")
                request = Path(args[-1])
                _candidate_job(state, args, env)
                if mode != "lease-deadline":
                    fault = family.fail(name, "prepare", mode)
                    return delivery.runner_budget.bounded_build.Result("failed", 0 if mode == "unretired-prepare" else 2,
                        fault, (), mode != "unretired-prepare", True, b"")
                return _retired()

            patch.setattr(delivery.runner_budget.bounded_build, "run_command", run)
            with pytest.raises(RuntimeError, match="prepare-failure|unretired-prepare|lease deadline"):
                delivery.build_candidate_films(state.ctx, state.selection, state.scratch, time.monotonic() + 120)
            assert len(seen) == 1 and delivery.read(state.inputs / "inputs.json") == state.original
            if mode != "lease-deadline":
                assert not any(state.scratch.glob("*/prepared-receipt.json"))


def test_candidate_first_cold_lease_is_once_and_clipped(monkeypatch):
    now = [10.0]
    owner = SimpleNamespace(work_end=2000.0, clock=lambda: now[0])
    faults = []
    family = SimpleNamespace(first_fault=None)
    def fail(name, phase, message):
        if family.first_fault is None:
            family.first_fault = (name, phase, message)
        faults.append(family.first_fault)
        return family.first_fault
    family.fail = fail
    monkeypatch.setattr(delivery, "phase", lambda name: now[0])
    monkeypatch.setattr(delivery, "stop", lambda name, began, end: None)
    lock = Lock()
    allowances = iter((delivery.COLD_LINK_SECONDS,) + (delivery.LINK_SECONDS,) * 3)
    ends = []
    for slug in reversed(local.SLUGS):
        with delivery.candidate_link_lease(lock, owner, family, slug, allowances) as end:
            assert lock.locked()
            ends.append(end - now[0])
        assert not lock.locked()
        now[0] += 1
    assert ends == [300, 240, 240, 240] and not faults
    with pytest.raises(StopIteration):
        next(allowances)
    owner.work_end = now[0] + 7
    allowances = iter((delivery.COLD_LINK_SECONDS, delivery.LINK_SECONDS))
    with delivery.candidate_link_lease(lock, owner, family, "clipped", allowances) as end:
        assert end == owner.work_end
    assert next(allowances) == delivery.LINK_SECONDS


def test_candidate_cancelled_wait_and_failed_lease_cannot_grant_cold_again(monkeypatch):
    now = [10.0]
    owner = SimpleNamespace(work_end=1000.0, clock=lambda: now[0])
    family = SimpleNamespace(first_fault=None)
    def fail(name, phase, message):
        if family.first_fault is None:
            family.first_fault = (name, phase, message)
        return family.first_fault
    family.fail = fail
    monkeypatch.setattr(delivery, "phase", lambda name: now[0])
    monkeypatch.setattr(delivery, "stop", lambda name, began, end: None)
    class CancelledWait:
        def acquire(self, *, timeout):
            assert 0 < timeout <= .1
            fail("peer", "prepare", "first peer fault")
            return False
        def release(self):
            pytest.fail("cancelled wait never acquired the lock")
    allowances = iter((delivery.COLD_LINK_SECONDS, delivery.LINK_SECONDS))
    with pytest.raises(ValueError, match="family closed"):
        with delivery.candidate_link_lease(CancelledWait(), owner, family, "waiting", allowances):
            pytest.fail("cancelled waiter entered")
    assert next(allowances) == delivery.COLD_LINK_SECONDS
    family.first_fault = None
    allowances = iter((delivery.COLD_LINK_SECONDS,) + (delivery.LINK_SECONDS,) * 3)
    lock = Lock()
    first = ValueError("receipt failure")
    with pytest.raises(ValueError) as caught:
        with delivery.candidate_link_lease(lock, owner, family, "first", allowances):
            raise first
    assert caught.value is first and family.first_fault[1] == "link-receive"
    assert not lock.locked()
    with pytest.raises(ValueError, match="family closed"):
        with delivery.candidate_link_lease(lock, owner, family, "next", allowances):
            pytest.fail("failed family granted another lease")
    assert next(allowances) == delivery.LINK_SECONDS


def test_candidate_receiving_expiry_is_owned_under_lease(tmp_path, monkeypatch):
    from contextlib import contextmanager

    for retired in (True, False):
        with monkeypatch.context() as patch:
            state = _candidate_control(tmp_path / str(retired), patch, slots=2)
            state.strict["owned"] = True
            lease = _ObservedLease()
            patch.setattr(delivery, "Lock", lambda: lease)
            first_link, peer_prepared, retirement_observed = Event(), Event(), Event()
            writers, faults, releases, receivers = [], [], [], []
            patch.setenv("GH_TOKEN", "test-token-must-not-reach-child")
            patch.setenv("GITHUB_TOKEN", "test-token-must-not-reach-child")

            @contextmanager
            def scratch(owns_children, *, retain_success=False):
                assert owns_children and retain_success
                yield state.scratch
            patch.setattr(delivery, "handoff_scratch", scratch)
            # Keep the original deliberate late-outer scenario reachable in this fixture.
            patch.setattr(delivery, "CANDIDATE_HARD_SECONDS", 120)
            native_owner = delivery.native_owner
            late_clock = []
            outer_work_end = []

            def clock():
                return late_clock[0] if late_clock else time.monotonic()

            def owner(end):
                result = native_owner(end, clock=clock)
                outer_work_end.append(result.work_end)
                return result

            patch.setattr(delivery, "native_owner", owner)

            def run(name, args, *, cwd, env, family, window):
                assert "GH_TOKEN" not in env and "GITHUB_TOKEN" not in env
                request = Path(args[-1]); slug = request.parent.name
                assert window.cleanup_reserve == delivery.NATIVE_RETIRE_SECONDS
                if name == "film-local/candidate-authority":
                    assert not state.predecessor and window.work_end == delivery.read(request)["deadline"]
                elif name.endswith("/prepare"):
                    if slug != local.SLUGS[0]:
                        assert first_link.wait(2)
                    _candidate_job(state, args, env)
                    if slug != local.SLUGS[0]:
                        peer_prepared.set()
                    return _retired()
                elif name.endswith("/link"):
                    assert lease.lock.locked()
                    writers.append(slug)
                    first_link.set()
                    assert peer_prepared.wait(2) and lease.queued.wait(2)
                elif name.endswith("/receive-link"):
                    assert lease.lock.locked() and lease.queued.is_set()
                    assert args[3] == "receive-link" and window.work_end == delivery.read(request)["deadline"]
                    assert window.work_end == outer_work_end[0]
                    assert window.work_end - clock() == 5
                    receivers.append(name)
                    fault = family.fail(name, "deadline", "receiving operation work deadline")
                    faults.append(fault)
                    retirement_observed.set()
                    # Model both retired timeout and unresolved retirement.
                    # This is not a claim about a Windows Job execution.
                    return delivery.runner_budget.bounded_build.Result("failed", None, fault, (), retired, True, b"")
                else:
                    assert name.endswith("/receive-prepared")
                _candidate_job(state, args, env)
                if name.endswith("/link"):
                    # State just after native retirement with five seconds of outer work left.
                    late_clock.append(outer_work_end[0] - 5)
                return _retired()

            def release():
                assert lease.lock.locked() and lease.queued.is_set() and retirement_observed.is_set()
                assert faults and faults[0].phase == "deadline"
                releases.append(faults[0])
            lease.on_release = release
            patch.setattr(delivery.runner_budget.bounded_build, "run_command", run)
            with pytest.raises(RuntimeError, match="receiving operation work deadline"):
                delivery.dispatch("candidate-films")
            assert writers == [local.SLUGS[0]] and len(receivers) == 1 and releases
            assert all(fault is faults[0] for fault in releases)
            assert delivery.read(state.inputs / "inputs.json") == state.original
            assert not any((state.inputs / "production" / slug / "receipt.json").exists() for slug in local.SLUGS)


def test_candidate_preparation_receipt_and_final_promotion_respect_completed_writes(tmp_path, monkeypatch):
    from contextlib import contextmanager
    import independent_builds

    modes = ("early", "late-producer", "helper-equal", "prepare-equal", "prepare-late",
             "binding-equal", "binding-late", "context-equal")
    for mode in modes:
        with monkeypatch.context() as patch:
            state = _candidate_control(tmp_path / mode, patch, slots=1)
            now = [100.0]
            clock = lambda: now[0]
            native_owner = delivery.native_owner
            owners, calls = [], []
            receive_ends = {}
            save = delivery.save
            write_new = delivery.production.write_new

            def owner(deadline):
                result = native_owner(deadline, clock=clock)
                owners.append(result)
                assert result.hard_end == 3000.0 and result.work_end == 2980.0
                return result

            @contextmanager
            def scratch(owns_children, *, retain_success=False):
                assert owns_children and retain_success
                yield state.scratch
                if mode == "context-equal":
                    now[0] = owners[0].work_end

            def helper(*args, **kwargs):
                value = state.helper(*args, **kwargs)
                if mode == "helper-equal":
                    now[0] += delivery.CANDIDATE_HELPER_SECONDS
                return value

            def run(name, args, *, cwd, env, family, window):
                request = Path(args[-1])
                mode_name = args[3]
                calls.append(mode_name)
                _candidate_job(state, args, env)
                if mode_name == "prepare-candidate":
                    row = delivery.read(request)
                    assert window.work_end == row["prepare_deadline"] - 30
                    if mode == "late-producer" and request.parent.name == local.SLUGS[0]:
                        assert window.work_end - clock() == 1500
                        now[0] = window.work_end - 0.25
                elif mode_name == "receive-prepared":
                    row = delivery.read(request)
                    receive_ends[request.parent.name] = window.work_end
                    assert window.work_end == clock() + 30 <= row["prepare_deadline"]
                    if mode == "late-producer" and request.parent.name == local.SLUGS[0]:
                        assert window.work_end == row["prepare_deadline"] - 0.25
                        now[0] = window.work_end - 0.25
                        assert now[0] > row["prepare_deadline"] - 30
                return _retired()

            def write(root, name, raw):
                write_new(root, name, raw)
                if name == "prepared-receipt.json" and mode in ("prepare-equal", "prepare-late"):
                    now[0] = receive_ends[root.name] + (0.25 if mode == "prepare-late" else 0)

            def write_binding(path, value):
                save(path, value)
                if path == state.inputs / "inputs.json" and mode in ("binding-equal", "binding-late"):
                    now[0] = owners[0].work_end + (0.25 if mode == "binding-late" else 0)

            patch.setattr(delivery.time, "monotonic", clock)
            patch.setattr(delivery, "native_owner", owner)
            patch.setattr(delivery, "handoff_scratch", scratch)
            patch.setattr(independent_builds, "prepare_shared_digest_for_checkout", helper)
            patch.setattr(delivery.runner_budget.bounded_build, "run_command", run)
            patch.setattr(delivery.production, "write_new", write)
            patch.setattr(delivery, "save", write_binding)
            if mode in ("early", "late-producer"):
                delivery.dispatch("candidate-films")
            elif mode.startswith("prepare-"):
                with pytest.raises(RuntimeError, match="phase expired"):
                    delivery.dispatch("candidate-films")
            else:
                with pytest.raises(TimeoutError, match="phase expired"):
                    delivery.dispatch("candidate-films")

            binding = delivery.read(state.inputs / "inputs.json")
            if mode == "helper-equal":
                assert calls == ["candidate-authority"] and binding == state.original
            elif mode.startswith("prepare-"):
                first = state.scratch / local.SLUGS[0]
                assert (first / "prepared-receipt.json").is_file()
                assert not (first / "link-request.json").exists()
                assert calls == ["candidate-authority", "prepare-candidate", "receive-prepared"]
                assert binding == state.original
            else:
                assert calls.count("receive-link") == 4
                assert [demo["slug"] for demo in binding["binding"]["demos"]] == list(local.SLUGS)
            assert not delivery.PACKET.exists()


def test_candidate_source_preflight_refuses_count_and_size_before_transfer(tmp_path, monkeypatch):
    import nw05_export

    for mode in ("oversize", "count", "type", "roster"):
        with monkeypatch.context() as patch:
            state = _candidate_control(tmp_path / mode, patch)
            request = _candidate_requested(state, patch)
            target = state.targets[0]
            path, entry = next(iter(target["inputs"].items()))
            size = len(state.blobs[entry["blob"]])
            rows = [(path, "100644", "blob", size)]
            if mode == "oversize":
                rows[0] = (path, "100644", "blob", delivery.SOURCE_MEMBER_LIMIT + 1)
            elif mode == "count":
                target["inputs"] = {f"samples/{request.parent.name}/member-{i}":
                    dict(entry, name=f"member-{i}") for i in range(delivery.SOURCE_MEMBER_COUNT + 1)}
                rows = [(name, "100644", "blob", size) for name in target["inputs"]]
            elif mode == "type":
                rows[0] = (path, "040000", "tree", 0)
            else:
                rows[0] = (f"samples/{request.parent.name}/unclassified", "100644", "blob", size)
            observed = []

            def metadata(args, *, ceiling, deadline, sink):
                assert args[:2] == ["ls-tree", "-rlz"], "payload transfer must not start"
                observed.append("metadata")
                raw = b"".join(f"{kind_mode} {kind} {entry['blob']} {length}\t{name}\0".encode()
                    for name, kind_mode, kind, length in rows)
                assert len(raw) <= ceiling
                sink(raw)
                return len(raw)

            def forbidden(*args, **kwargs):
                pytest.fail("rejected source metadata reached staging/export")
            patch.setattr(delivery, "candidate_git_stream", metadata)
            patch.setattr(delivery, "stage_candidate_sources", forbidden)
            patch.setattr(nw05_export, "export_film_composition", forbidden)
            with pytest.raises(ValueError, match="before transfer|member count|source object|source roster"):
                delivery.prepare_candidate_worker(request)
            assert observed == ["metadata"]
            assert not (state.inputs / "production" / request.parent.name).exists()
            assert not (request.parent / "prepared").exists()
            assert not (request.parent / "prepared-result.json").exists()
            if mode != "roster":
                assert not state.authenticated  # Even catalog/PLAN reads follow this cap.


def test_candidate_blob_transfer_is_streamed_exact_and_accepts_empty_sources(tmp_path, monkeypatch):
    import os
    import subprocess

    repo = tmp_path / "repository"
    repo.mkdir()
    slug = local.SLUGS[0]
    source = repo / "samples" / slug
    source.mkdir(parents=True)
    payload = b"bounded neutral source\n" * ((1 << 20) // 23) + b"tail"
    # Cross the one-MiB chunk boundary without an oversized fixture.
    payload += b"x" * ((1 << 20) + 17 - len(payload))
    (source / "neutral.nwgraph").write_bytes(payload)
    (source / ".gitignore").write_bytes(b"")

    def git(*args):
        tls = ["-c", "http.sslCAInfo=" + os.environ.get("SSL_CERT_FILE", "")]
        return subprocess.check_output(["git", *tls, "-C", str(repo), *args], timeout=10,
                                       stderr=subprocess.PIPE).strip()
    git("init", "--quiet")
    git("add", "--", "samples")
    tree = git("write-tree").decode()
    monkeypatch.setattr(delivery, "ROOT", repo)
    end = time.monotonic() + 10
    roster = delivery.candidate_source_roster({"source": tree}, (slug,), end)[slug]
    target = {"inputs": {path: {"name": Path(path).name, "blob": row["blob"], "role": "docs"}
                         for path, row in roster.items()}}
    out = tmp_path / "received"
    out.mkdir()
    stream = delivery.candidate_git_stream
    chunks = []

    def observed(args, *, ceiling, deadline, sink):
        def receive(chunk):
            chunks.append(len(chunk))
            sink(chunk)
        return stream(args, ceiling=ceiling, deadline=deadline, sink=receive)
    monkeypatch.setattr(delivery, "candidate_git_stream", observed)
    delivery.stage_candidate_sources(target, out, roster, end)
    assert (out / "source/neutral.nwgraph").read_bytes() == payload
    assert (out / "source/.gitignore").read_bytes() == b""
    assert chunks == [1 << 20, 17]
    received = delivery.bounded_members(out / "source",
        {entry["name"]: delivery.SOURCE_MEMBER_LIMIT for entry in target["inputs"].values()}, git_blobs=True)
    assert received[".gitignore"]["bytes"] == 0
    assert all(received[entry["name"]]["blob"] == entry["blob"] for entry in target["inputs"].values())
    bad = deepcopy(roster)
    path = f"samples/{slug}/neutral.nwgraph"
    bad[path]["bytes"] -= 1
    rejected = tmp_path / "rejected"
    rejected.mkdir()
    chunks.clear()
    with pytest.raises(ValueError, match="transfer exceeds byte bound"):
        delivery.stage_candidate_sources(target, rejected, bad, end)
    assert chunks == [1 << 20]  # The surplus-containing chunk never reaches the file sink.
    assert (rejected / "source/neutral.nwgraph").stat().st_size == 1 << 20
    assert (source / "neutral.nwgraph").read_bytes() == payload


def test_owned_export_child_validates_actual_editable_film_before_export(tmp_path, monkeypatch, capsys):
    from contextlib import contextmanager
    import nw03_compiler as compiler
    import nw05_export
    import nw20_whole_film as whole

    state = _candidate_control(tmp_path, monkeypatch)
    link, record = _candidate_sealed(state, monkeypatch)
    folder = link.parent
    request = folder / "request.json"
    # Replace synthetic source bytes with the existing small ordinary neutral
    # composition. This test ends at the first atlas boundary, never lowering.
    fixture = ROOT / "fixtures/release-samples/chromatic-transit"
    target = state.targets[0]
    target["inputs"] = {}
    for original, name, role in (("chromatic-transit.nwgraph", folder.name + ".nwgraph", "graph"),
                                 ("orb.nwgraph", "orb.nwgraph", "children"), ("step.song.json", "step.song.json", "score")):
        raw = (fixture / original).read_bytes(); oid = delivery.production.blob(raw)
        state.blobs[oid] = raw
        target["inputs"]["samples/" + folder.name + "/" + name] = {"name": name, "role": role, "blob": oid}
    target["score_sha256"] = "bf44bd3a2c13f93e7068c71c48b1ac47c88cd4cc27169f689421a7c12b834c9e"
    delivery.shutil.rmtree(state.inputs / "production" / folder.name)
    delivery.shutil.rmtree(folder / "prepared")
    for name in ("prepared-result.json", "prepared-receipt.json", "link-request.json"):
        (folder / name).unlink()
    @contextmanager
    def private(path, root, *, expected_hash):
        assert path == folder / "nw_graph_cli.exe" and root == folder and delivery.sha(path) == expected_hash
        yield
    monkeypatch.setattr(compiler, "_verified_nw02_executable", private)
    monkeypatch.setattr(compiler.GraphDocument, "semantic_digest", lambda _: "sha256:v1:" + "1" * 64)
    def forbidden(*args, **kwargs):
        pytest.fail("no native helper, lowering or DXC is part of this source authority control")
    monkeypatch.setattr(compiler, "_native_nw02_digest", forbidden)
    monkeypatch.setattr(whole, "compile_whole", forbidden)
    monkeypatch.setattr(whole, "lower_program", forbidden)
    accepted = []
    class Validated(RuntimeError):
        pass
    def atlas(film, extent):
        accepted.append((film, extent))
        raise Validated("ordinary actual read accepted before atlas")
    monkeypatch.setattr(whole, "overlay_atlas", atlas)
    with pytest.raises(Validated), delivery.candidate_metadata_diagnostics("prepare-candidate", request):
        delivery.prepare_candidate_worker(request)
    rows = [json.loads(line.removeprefix(delivery.METADATA_TRACE_PREFIX))
            for line in capsys.readouterr().out.splitlines() if line.startswith(delivery.METADATA_TRACE_PREFIX)]
    stages = [(row["event"], row["stage"]) for row in rows if row["stage"] in
              ("source-staging", "ordinary-export", "producer-seal") and row["event"].startswith("stage-")]
    assert stages == [("stage-start", "source-staging"), ("stage-end", "source-staging"),
                      ("stage-start", "ordinary-export"), ("stage-failed", "ordinary-export")]
    assert rows[-1]["event"] == "worker-failed"
    assert all(row["target"] == folder.name and row["request"] == delivery.sha(request) for row in rows)
    assert len(accepted) == 1 and accepted[0][1] == (1920, 1080)
    delivery.shutil.rmtree(state.inputs / "production" / folder.name)
    target["score_sha256"] = "0" * 64
    with pytest.raises(nw05_export.ExportError, match="raster, soundtrack or endpoint"):
        delivery.prepare_candidate_worker(request)
    assert len(accepted) == 1 and not (folder / "prepared-result.json").exists()


def test_candidate_checkout_batch_keeps_git_normalization_and_exact_order(tmp_path, monkeypatch):
    import os
    import subprocess

    repo = (tmp_path / "repository").resolve()
    repo.mkdir()
    contents = {".gitattributes": b"*.txt text eol=lf\n"}
    contents.update({f"file-{i:03}.txt": f"neutral member {i}\n".encode() for i in range(129)})
    contents["empty.txt"] = b""
    for name, raw in contents.items():
        (repo / name).write_bytes(raw)
    tls = ["-c", "http.sslCAInfo=" + os.environ.get("SSL_CERT_FILE", "")]
    for args in (["init", "--quiet"], ["add", "--", "."]):
        subprocess.check_output(["git", *tls, "-C", str(repo), *args], timeout=10, stderr=subprocess.PIPE)
    targets = [{"inputs": {name: {"blob": delivery.production.blob(raw)} for name, raw in contents.items()}}]
    # The independent expected objects are canonical bytes, while the actual
    # query must retain Git's checkout normalization and accept an empty file.
    (repo / "file-000.txt").write_bytes(contents["file-000.txt"].replace(b"\n", b"\r\n"))
    monkeypatch.setattr(delivery, "ROOT", repo)
    stream, calls = delivery.candidate_git_stream, []

    def observed(args, *, ceiling, deadline, sink):
        calls.append((list(args), ceiling))
        return stream(args, ceiling=ceiling, deadline=deadline, sink=sink)
    monkeypatch.setattr(delivery, "candidate_git_stream", observed)
    delivery.candidate_checkout_sources(targets, time.monotonic() + 10)
    assert [len(args) - 2 for args, _ in calls] == [128, 3]
    assert [name for args, _ in calls for name in args[2:]] == list(contents)
    assert all(args[:2] == ["hash-object", "--"] and limit == 42 * (len(args) - 2)
               for args, limit in calls)

    (repo / "file-128.txt").write_bytes(b"changed content\n")
    calls.clear()
    with pytest.raises(ValueError, match="consumed checkout source differs"):
        delivery.candidate_checkout_sources(targets, time.monotonic() + 10)
    assert len(calls) == 2  # A real second-batch content mutation cannot pass.
    (repo / "file-128.txt").write_bytes(contents["file-128.txt"])

    (repo / "empty.txt").unlink()
    calls.clear()
    with pytest.raises(ValueError, match="ordinary immutable bundle member"):
        delivery.candidate_checkout_sources(targets, time.monotonic() + 10)
    assert calls == []  # The complete path precheck precedes even the first batch.
    (repo / "empty.txt").mkdir()
    with pytest.raises(ValueError, match="ordinary immutable bundle member"):
        delivery.candidate_checkout_sources(targets, time.monotonic() + 10)
    assert calls == []


def test_candidate_checkout_batch_refuses_bad_roster_and_output_before_use(tmp_path, monkeypatch):
    import subprocess

    repo = tmp_path.resolve()
    contents = {"a.txt": b"a\n", "b.txt": b"b\n"}
    for name, raw in contents.items():
        (repo / name).write_bytes(raw)
    entries = {name: {"blob": delivery.production.blob(raw)} for name, raw in contents.items()}
    targets = [{"inputs": entries}]
    monkeypatch.setattr(delivery, "ROOT", repo)
    calls, reply = [], {}
    hashes = [entry["blob"] for entry in entries.values()]
    normal = ("\n".join(hashes) + "\n").encode()

    def transfer(args, *, ceiling, deadline, sink):
        calls.append((list(args), ceiling))
        sink(reply["raw"])
        return reply["count"]
    monkeypatch.setattr(delivery, "candidate_git_stream", transfer)
    for raw in (normal, ("\r\n".join(hashes) + "\r\n").encode()):
        reply.update(raw=raw, count=len(raw))
        delivery.candidate_checkout_sources(targets, time.monotonic() + 10)
        assert calls[-1] == (["hash-object", "--", *entries], 84)

    mutants = [b"", normal + (hashes[0] + "\n").encode(),
               ("g" * 40 + "\n" + hashes[1] + "\n").encode(),
               ("\n".join(reversed(hashes)) + "\n").encode(),
               b"\xff\n", b"x" * 85, normal[:-1], normal.replace(b"\n", b"\v")]
    for raw, reported in [(raw, len(raw)) for raw in mutants] + [(normal, len(normal) + 1)]:
        calls.clear()
        reply.update(raw=raw, count=reported)
        with pytest.raises(ValueError, match="candidate checkout|consumed checkout source"):
            delivery.candidate_checkout_sources(targets, time.monotonic() + 10)
        assert len(calls) == 1

    calls.clear()
    with pytest.raises(ValueError, match="conflicting candidate checkout source"):
        delivery.candidate_checkout_sources([targets[0], {"inputs": {"a.txt": entries["b.txt"]}}],
                                            time.monotonic() + 10)
    assert calls == []
    with monkeypatch.context() as patch:
        patch.setattr(delivery, "SOURCE_MEMBER_COUNT", 1)
        with pytest.raises(ValueError, match="source count bound"):
            delivery.candidate_checkout_sources(targets, time.monotonic() + 10)
        assert calls == []

    # Bound the actual Windows-serialized argv, including root/TLS arguments.
    single = [{"inputs": {"a.txt": entries["a.txt"]}}]
    units = len(subprocess.list2cmdline(delivery.candidate_git_argv(
        ["hash-object", "--", "a.txt"])).encode("utf-16-le")) // 2 + 1
    reply.update(raw=(hashes[0] + "\n").encode(), count=41)
    monkeypatch.setattr(delivery, "CHECKOUT_HASH_ARG_UNITS", units)
    delivery.candidate_checkout_sources(single, time.monotonic() + 10)
    assert len(calls) == 1
    calls.clear()
    monkeypatch.setattr(delivery, "CHECKOUT_HASH_ARG_UNITS", units - 1)
    with pytest.raises(ValueError, match="command-line bound"):
        delivery.candidate_checkout_sources(single, time.monotonic() + 10)
    assert calls == []


def test_candidate_call_preserves_fractional_absolute_cutoff(monkeypatch):
    # The observed upward rounding and its neighboring downward-rounding case.
    ends = (238.937872606, 238.93787260600007)
    assert (ends[0] + 20) - 20 > ends[0]
    assert (ends[1] + 20) - 20 < ends[1]
    for end in ends:
        owner = delivery.runner_budget.OwnedBuilds(1000, 900, 900, 20, clock=lambda: 200.0)
        owner.clock = iter((200.0, 200.001, 200.002, 200.003, 200.004)).__next__
        seen = []

        def run(name, args, *, cwd, env, family, window):
            seen.append(window)
            return _retired()
        monkeypatch.setattr(delivery.runner_budget.bounded_build, "run_command", run)
        delivery.candidate_call(owner, "fractional-cutoff", owner.family(), ["unused"], env={}, end=end)
        assert len(seen) == 1 and seen[0].work_end == end
        assert seen[0].hard_end == end + 20 and seen[0].owner_hard_end <= owner.hard_end
        owner.clock = lambda: end
        with pytest.raises(ValueError, match="deadline before operation admission"):
            delivery.candidate_call(owner, "expired-cutoff", owner.family(), ["unused"], env={}, end=end)
        assert len(seen) == 1


def _retire_candidate_child(name, args, cwd, env, family, window, set_clock, *, offset, peer_fault=False):
    """Run the real owner finalizer with gated stdout and a controlled Job close."""
    from test_ci_bounded_build import Child, Job

    build = delivery.runner_budget.bounded_build
    closed = Event()

    class Stream(BytesIO):
        def read(self, size):
            assert closed.wait(2), "stdout must drain after its Job closes"
            return super().read(size)

    class ExitedChild(Child):
        def poll(self):
            assert self.released.is_set()
            set_clock(window.work_end - 0.5)
            return super().poll()

    class ClosingJob(Job):
        def close(self):
            assert self.child.handle_closed and self.active() == 0
            set_clock(window.work_end + offset)
            if peer_fault:
                family.fail("peer", "exit", "earlier peer fault")
            closed.set()

    child = ExitedChild(code=0, output=Stream(b"retired stdout\n"))
    return build._run(name, args, cwd, env, family, window, lambda _: None,
                      job_factory=ClosingJob, child_factory=lambda *_: child)


def test_candidate_call_counts_job_and_stream_retirement_inside_phase(monkeypatch):
    build = delivery.runner_budget.bounded_build

    for phase in ("prepare", "link"):
        for offset, peer_fault in ((-0.25, False), (0.0, False), (0.25, False), (0.25, True)):
            now = [100.0]
            owner = delivery.runner_budget.OwnedBuilds(60, 40, 40, 20, clock=lambda: now[0])
            family = owner.family()
            results = []

            def run(name, args, *, cwd, env, family, window):
                result = _retire_candidate_child(name, args, cwd, env, family, window,
                                                 lambda at: now.__setitem__(0, at),
                                                 offset=offset, peer_fault=peer_fault)
                results.append(result)
                return result

            monkeypatch.setattr(build, "run_command", run)
            name = f"film-local/FHD/control/{phase}"
            if peer_fault:
                with pytest.raises(delivery.runner_budget.BoundedCommandFailure, match="earlier peer fault"):
                    delivery.candidate_call(owner, name, family, ["unused"], env={}, end=140.0)
                assert family.first_fault.command == "peer"
            elif offset >= 0:
                with pytest.raises(TimeoutError, match="retirement reached candidate phase deadline"):
                    delivery.candidate_call(owner, name, family, ["unused"], env={}, end=140.0)
                assert family.first_fault.phase == "phase-retirement-deadline"
                assert family.first_fault.command == name
            else:
                accepted_at = delivery.candidate_call(owner, name, family, ["unused"], env={}, end=140.0)
                assert accepted_at == 139.75 and family.first_fault is None
            result, = results
            assert result.returncode == 0 and result.safe_to_release and result.tail == b"retired stdout\n"
            assert result.status == ("cancelled" if peer_fault else "succeeded")


def test_candidate_four_slot_budget_counts_retirement_and_reserves_cleanup(monkeypatch):
    now = [100.0]
    hard_end = 3000.0
    owner = delivery.native_owner(hard_end, clock=lambda: now[0])
    assert (delivery.CANDIDATE_WORK_SECONDS, delivery.CANDIDATE_HARD_SECONDS) == (2880, 2900)
    assert owner.work_end == 2980.0 and owner.hard_end == hard_end
    family = owner.family()
    windows = []

    def run(name, args, *, cwd, env, family, window):
        windows.append(window)
        return _retire_candidate_child(name, args, cwd, env, family, window,
                                       lambda at: now.__setitem__(0, at), offset=-0.25)

    monkeypatch.setattr(delivery.runner_budget.bounded_build, "run_command", run)
    monkeypatch.setattr(delivery, "phase", lambda _: now[0])
    monkeypatch.setattr(delivery, "stop", lambda *args: None)

    delivery.candidate_call(owner, "authority", family, ["unused"], env={},
                            end=now[0] + delivery.AUTHORITY_SECONDS, phase="source")
    now[0] += delivery.CANDIDATE_HELPER_SECONDS - 0.25
    # In the four-slot envelope these four concurrent chains contribute one maximum.
    prepare_end = now[0] + delivery.PREPARE_SECONDS + delivery.PREPARE_RECEIVE_SECONDS
    production = delivery.candidate_call(owner, "prepare", family, ["unused"], env={},
                                         end=prepare_end - delivery.PREPARE_RECEIVE_SECONDS)
    receive_end = min(prepare_end, production + delivery.PREPARE_RECEIVE_SECONDS)
    delivery.candidate_call(owner, "receive-prepared", family, ["unused"], env={}, end=receive_end)
    assert receive_end - production == 30

    allowances = iter((delivery.COLD_LINK_SECONDS,) + (delivery.LINK_SECONDS,) * 3)
    lock = Lock()
    for slug in local.SLUGS:
        with delivery.candidate_link_lease(lock, owner, family, slug, allowances) as end:
            linked_at = delivery.candidate_call(owner, slug + "/link", family, ["unused"], env={}, end=end)
            delivery.candidate_call(owner, slug + "/receive-link", family, ["unused"], env={},
                                    end=min(owner.work_end, linked_at + delivery.LINK_RECEIVE_SECONDS))
    assert [item.work_end for item in windows] == [130.0, 1749.5, 1779.25, 2079.0, 2108.75,
                                                  2348.5, 2378.25, 2618.0, 2647.75, 2887.5, 2917.25]
    assert all(item.effective_hard_end == item.work_end + 20 for item in windows)
    assert now[0] + delivery.CANDIDATE_PARENT_SECONDS == owner.work_end - 3
    now[0] = owner.work_end
    with pytest.raises(ValueError, match="before operation admission"):
        delivery.candidate_call(owner, "cleanup-is-not-work", family, ["unused"], env={}, end=owner.work_end)


def test_candidate_metadata_diagnostics_preserve_failure_stage_and_command(tmp_path, monkeypatch, capsys):
    import os
    import subprocess

    repo = (tmp_path / "repository").resolve()
    repo.mkdir()
    tls = ["-c", "http.sslCAInfo=" + os.environ.get("SSL_CERT_FILE", "")]
    subprocess.check_output(["git", *tls, "-C", str(repo), "init", "--quiet"],
                            timeout=10, stderr=subprocess.PIPE)
    folder = tmp_path.resolve() / "candidate-authority"
    folder.mkdir()
    request = folder / "request.json"
    delivery.save(request, {"neutral": True})
    monkeypatch.setattr(delivery, "ROOT", repo)
    monkeypatch.setenv("NW_METADATA_TRACE_SECRET", "must-not-appear-in-the-metadata-log")
    with pytest.raises(ValueError, match="candidate Git transfer failed"):
        with delivery.candidate_metadata_diagnostics("candidate-authority", request):
            with delivery.candidate_metadata_stage("source-roster"):
                delivery.candidate_git_stream(["cat-file", "blob", "0" * 40], ceiling=64,
                    deadline=time.monotonic() + 10, sink=lambda chunk: None)
    logged = capsys.readouterr().out
    rows = [json.loads(line[len(delivery.METADATA_TRACE_PREFIX):]) for line in logged.splitlines()
            if line.startswith(delivery.METADATA_TRACE_PREFIX)]
    assert [row["event"] for row in rows] == [
        "worker-start", "stage-start", "command-start", "stage-failed", "worker-failed"]
    command = rows[2]
    assert command["stage"] == "source-roster" and command["commands"] == 1
    assert command["last_started_command"]["program"] == "git"
    assert command["last_started_command"]["verb"] == "cat-file"
    assert rows[-1]["last_started_command"]["stage"] == "source-roster"
    assert all(row["request"] == delivery.worker_record_sha(folder, request.name) for row in rows)
    assert all(len(line.encode("ascii")) + 1 <= 1024 for line in logged.splitlines())
    assert len(logged.encode()) <= delivery.METADATA_TRACE_BYTES + 2048
    assert "must-not-appear" not in logged and str(repo) not in logged
    assert delivery._METADATA_TRACE.get() is None

    # Both telemetry limits truncate observations without vetoing real children.
    for limit in ("METADATA_TRACE_COMMANDS", "METADATA_TRACE_BYTES"):
        with monkeypatch.context() as patch:
            patch.setattr(delivery, limit, 1)
            with delivery.candidate_metadata_diagnostics("candidate-authority", request):
                with delivery.candidate_metadata_stage("source-roster"):
                    for _ in range(2):
                        actual = bytearray()
                        delivery.candidate_git_stream(["rev-parse", "--show-toplevel"], ceiling=4096,
                            deadline=time.monotonic() + 10, sink=actual.extend)
                        assert Path(actual.decode().strip()) == repo
            limited = capsys.readouterr().out
            rows = [json.loads(line[len(delivery.METADATA_TRACE_PREFIX):]) for line in limited.splitlines()
                    if line.startswith(delivery.METADATA_TRACE_PREFIX)]
            assert rows[-1]["event"] == "worker-end" and rows[-1]["truncated"]
            assert len(limited.encode()) <= delivery.METADATA_TRACE_BYTES + 2048
            if limit == "METADATA_TRACE_COMMANDS":
                assert rows[-1]["commands"] == 1 and "last_started_command" not in rows[-1]
    assert delivery._METADATA_TRACE.get() is None

    # CPython Windows supplies a serialized line, and executable may be None.
    # Never echo the full line, environment, paths, or unknown operand values.
    secret = "must-not-appear-in-the-metadata-log"
    line = subprocess.list2cmdline([r"C:\Program Files\Git\bin\git.exe", "-c", "token=" + secret,
                                   "-C", r"C:\private source", "cat-file", "blob", secret])
    with delivery.candidate_metadata_diagnostics("candidate-authority", request):
        with delivery.candidate_metadata_stage("source-roster"):
            for executable in (None, "git"):
                sys.audit("subprocess.Popen", executable, line, None, {"secret": secret})
            sys.audit("subprocess.Popen", secret, {"foreign": secret}, None, {})
    windows = capsys.readouterr().out
    rows = [json.loads(row[len(delivery.METADATA_TRACE_PREFIX):]) for row in windows.splitlines()
            if row.startswith(delivery.METADATA_TRACE_PREFIX)]
    commands = [row["last_started_command"] for row in rows if row["event"] == "command-start"]
    assert len(commands) == 3
    assert all(row["program"] == "git" and row["verb"] == "cat-file"
               and row["form"] == "command-line" for row in commands[:2])
    assert commands[-1]["program"] == commands[-1]["verb"] == commands[-1]["form"] == "other"
    assert secret not in windows and "private source" not in windows

    # Cross the real filename entry point into the module imported by the
    # ordinary linker. Only the neutral worker body is substituted; no export.
    import runpy
    linked = tmp_path / local.SLUGS[0]
    linked.mkdir()
    link_request = linked / "request.json"
    delivery.save(link_request, {"neutral": True})
    def imported_gate(request):
        from ci.film_local_delivery import candidate_metadata_stage, candidate_git_stream
        assert request == link_request
        with candidate_metadata_stage("source-roster"):
            candidate_git_stream(["cat-file", "blob", "0" * 40], ceiling=64,
                                 deadline=time.monotonic() + 10, sink=lambda chunk: None)
    with monkeypatch.context() as patch:
        patch.setattr(delivery, "link_candidate_worker", imported_gate)
        patch.setattr(sys, "argv", delivery.worker_command("link-candidate", link_request)[2:])
        patch.setattr(sys, "path", list(sys.path))
        patch.delenv("GH_TOKEN", raising=False)
        patch.delenv("GITHUB_TOKEN", raising=False)
        with pytest.raises(ValueError, match="candidate Git transfer failed"):
            runpy.run_path(delivery.__file__, run_name="__main__")
    scripted = capsys.readouterr().out
    rows = [json.loads(row[len(delivery.METADATA_TRACE_PREFIX):]) for row in scripted.splitlines()
            if row.startswith(delivery.METADATA_TRACE_PREFIX)]
    assert rows[-1]["event"] == "worker-failed" and rows[-1]["commands"] == 1
    assert rows[-1]["last_started_command"]["verb"] == "cat-file"
    assert rows[-1]["last_started_command"]["stage"] == "source-roster"
    assert all(row["request"] == delivery.worker_record_sha(linked, link_request.name) for row in rows)
    assert delivery._METADATA_TRACE.get() is None

    def output_failure(*args, **kwargs):
        raise OSError("diagnostic output unavailable")
    with monkeypatch.context() as patch:
        patch.setattr(delivery, "print", output_failure, raising=False)
        with pytest.raises(ValueError, match="candidate Git transfer failed"):
            with delivery.candidate_metadata_diagnostics("candidate-authority", request):
                with delivery.candidate_metadata_stage("source-roster"):
                    delivery.candidate_git_stream(["cat-file", "blob", "0" * 40], ceiling=64,
                        deadline=time.monotonic() + 10, sink=lambda chunk: None)

    # Receive that actual worker diagnostic through the existing owner's
    # failure boundary without replacing its result, first fault or retirement.
    owner = delivery.runner_budget.OwnedBuilds(20, 20, 20, 5)
    family = owner.family()
    observed = {}
    def failed(name, args, *, cwd, env, family, window):
        fault = family.fail(name, "deadline", "original metadata operation failure")
        result = delivery.runner_budget.bounded_build.Result(
            "failed", None, fault, (), True, True, logged.encode()[-8192:])
        observed.update(fault=fault, result=result)
        return result
    monkeypatch.setattr(delivery.runner_budget.bounded_build, "run_command", failed)
    args = [sys.executable, "-B", str(delivery.__file__), "candidate-authority", "--request", str(request)]
    with pytest.raises(delivery.runner_budget.BoundedCommandFailure) as caught:
        delivery.candidate_call(owner, "neutral-metadata", family, args, env={}, end=owner.work_end)
    assert caught.value.result is observed["result"] and family.first_fault is observed["fault"]
    received = capsys.readouterr().out
    assert "LAST observed " + delivery.METADATA_TRACE_PREFIX in received
    assert '"verb":"cat-file"' in received and '"stage":"source-roster"' in received
    assert "must-not-appear" not in received
    with monkeypatch.context() as patch:
        patch.setattr(delivery, "print", output_failure, raising=False)
        family = owner.family()  # A separate failing operation has its own first-fault family.
        with pytest.raises(delivery.runner_budget.BoundedCommandFailure) as caught:
            delivery.candidate_call(owner, "neutral-metadata", family, args, env={}, end=owner.work_end)
        assert caught.value.result is observed["result"] and family.first_fault is observed["fault"]


def test_candidate_prepared_gate_binds_exact_identity_paths_options_and_members(tmp_path, monkeypatch):
    state = _candidate_control(tmp_path, monkeypatch)
    request, record = _candidate_sealed(state, monkeypatch)
    args = _candidate_gate_args(state, request)
    assert delivery.admit_candidate_prepared(request, **args) == record
    original_path = request.parent / "request.json"
    original = original_path.read_bytes()
    for group, values in (("context", {"source": "3" * 40, "tree": "4" * 40, "repository": "foreign/repo",
                            "run": "101", "attempt": "2", "plan_id": "5" * 64}),
                          ("candidate", {"role": "wrong", "pr": "229", "source_ref": "refs/heads/foreign",
                                         "base": "6" * 40})):
        for key, value in values.items():
            row = json.loads(original)
            row[group][key] = value
            delivery.save(original_path, row)
            with pytest.raises(ValueError):
                delivery.admit_candidate_prepared(request, **args)
    original_path.write_bytes(original)
    for key, value in (("profile", delivery.production.PROFILES[1]), ("target", "sample.theta"), ("slots", True),
                       ("helper_sha256", "0" * 64), ("deadline", time.monotonic() - 1)):
        row = json.loads(original); row[key] = value
        delivery.save(original_path, row)
        with pytest.raises(ValueError):
            delivery.admit_candidate_prepared(request, **args)
    original_path.write_bytes(original)
    for key in ("graph", "prepared", "output", "assets", "build"):
        with pytest.raises(ValueError, match="paths or ordinary export options"):
            delivery.admit_candidate_prepared(request, **dict(args, **{key: tmp_path / "foreign"}))
    for key, value in (("optimization", "O0"), ("composition_render_profile", "2160p"),
                       ("allow_test_payloads", True), ("dxc_executable", str(tmp_path / "foreign-dxc.exe"))):
        options = dict(args["options"], **{key: value})
        with pytest.raises(ValueError, match="ordinary export options"):
            delivery.admit_candidate_prepared(request, **dict(args, options=options))
    for name in delivery.PREPARED_LIMITS:
        path = args["prepared"] / name
        raw = path.read_bytes()
        path.unlink()
        with pytest.raises(ValueError, match="missing prepared inputs"):
            delivery.admit_candidate_prepared(request, **args)
        path.write_bytes(raw + b"mutation")
        with pytest.raises((ValueError, json.JSONDecodeError)):
            delivery.admit_candidate_prepared(request, **args)
        path.write_bytes(raw)
    extra = args["prepared"] / "unexpected"
    extra.mkdir()
    with pytest.raises(ValueError, match="unexpected prepared input"):
        delivery.admit_candidate_prepared(request, **args)
    extra.rmdir()
    header = args["prepared"] / "film_assets.h"
    raw = header.read_bytes()
    with header.open("wb") as stream:
        stream.truncate(delivery.PREPARED_LIMITS[header.name] + 1)
    with pytest.raises(ValueError, match="byte bound"):
        delivery.admit_candidate_prepared(request, **args)
    header.write_bytes(raw)
    if delivery.os.name != "nt":
        saved = tmp_path / "same-header"
        saved.write_bytes(raw)
        header.unlink(); header.symlink_to(saved)
        with pytest.raises(ValueError, match="linked or aliased"):
            delivery.admit_candidate_prepared(request, **args)
        header.unlink(); header.write_bytes(raw)
    source = args["graph"]
    saved = source.read_bytes()
    source.write_bytes(b"foreign source")
    with pytest.raises(ValueError, match="registered Git blobs"):
        delivery.admit_candidate_prepared(request, **args)
    source.write_bytes(saved)
    seal = request.parent / "prepared-receipt.json"
    saved = seal.read_bytes()
    seal.unlink()
    with pytest.raises(ValueError, match="ordinary immutable"):
        delivery.admit_candidate_prepared(request, **args)
    seal.write_bytes(saved)
    link = delivery.read(request)
    delivery.save(request, dict(link, receipt="0" * 64))
    with pytest.raises(ValueError, match="unsealed, foreign or changed"):
        delivery.admit_candidate_prepared(request, **args)
    delivery.save(request, link)
    for variable, value in (("NW_CI_CPU_SLOTS", "2"), ("TEMP", str(tmp_path)),
                            ("NW_CI_SHARED_DIGEST_SOURCE", "0" * 40)):
        with monkeypatch.context() as patch:
            patch.setenv(variable, value)
            with pytest.raises(ValueError, match="mutable roots or candidate child quota"):
                delivery.admit_candidate_prepared(request, **args)

    # Freeze the receipt just after link retirement. A receiver and parent
    # comparison that crossed the native deadline still use the original link bytes.
    owner_end = record["request"]["deadline"]
    link["deadline"] = owner_end - 30
    delivery.save(request, link)
    _candidate_linked(state, request)
    original_link = request.read_bytes()
    retired_at = link["deadline"] - 2.281
    receive_request = request.parent / "receive-link-request.json"
    receive_row = {"link": delivery.sha(request), "deadline": retired_at + delivery.LINK_RECEIVE_SECONDS}
    now = link["deadline"] + 1

    def remaining(end):
        if end <= now:
            raise TimeoutError("phase expired")
        return end - now

    monkeypatch.setattr(delivery, "remaining", remaining)
    delivery.save(receive_request, dict(receive_row, deadline=link["deadline"]))
    with pytest.raises(TimeoutError, match="phase expired"):
        delivery.receive_link_worker(receive_request)
    invalid = json.dumps(dict(receive_row, deadline=None)).replace('"deadline": null', '"deadline": 1e999')
    receive_request.write_text(invalid, encoding="ascii")
    with pytest.raises(ValueError, match="invalid film-local worker deadline"):
        delivery.receive_link_worker(receive_request)
    delivery.save(receive_request, dict(receive_row, deadline=owner_end + 1))
    with pytest.raises(ValueError, match="cutoff exceeds the candidate owner"):
        delivery.receive_link_worker(receive_request)
    delivery.save(receive_request, dict(receive_row, link="0" * 64))
    with pytest.raises(ValueError, match="foreign original link request"):
        delivery.receive_link_worker(receive_request)
    delivery.save(receive_request, receive_row)
    delivery.save(request, dict(link, deadline=link["deadline"] - 1))
    with pytest.raises(ValueError, match="foreign original link request"):
        delivery.receive_link_worker(receive_request)
    request.write_bytes(original_link)
    delivery.save(receive_request, dict(receive_row, unexpected=True))
    with pytest.raises(ValueError, match="invalid candidate link receiver request"):
        delivery.receive_link_worker(receive_request)
    delivery.save(receive_request, receive_row)
    with pytest.raises(ValueError, match="unexpected candidate link receiver request"):
        delivery.receive_link_worker(request)
    delivery.receive_link_worker(receive_request)
    target = record["target"]
    assert delivery.checked_link(request, link, receive_request, receive_row, record, target)["target"] == target["id"]
    checked = request.parent / "link-checked.json"
    returned = delivery.read(checked)
    for field in ("request", "receive_request"):
        delivery.save(checked, dict(returned, **{field: "0" * 64}))
        with pytest.raises(ValueError, match="incomplete owned link reception"):
            delivery.checked_link(request, link, receive_request, receive_row, record, target)
    delivery.save(receive_request, dict(receive_row, deadline=receive_row["deadline"] - 1))
    delivery.save(checked, dict(returned, receive_request=delivery.sha(receive_request)))
    with pytest.raises(ValueError, match="incomplete owned link reception"):
        delivery.checked_link(request, link, receive_request, receive_row, record, target)
    delivery.save(receive_request, receive_row)
    delivery.save(checked, returned)
    now = receive_row["deadline"]
    with pytest.raises(TimeoutError, match="phase expired"):
        delivery.checked_link(request, link, receive_request, receive_row, record, target)


def test_candidate_and_genuine_main_linker_gates_keep_separate_authority(tmp_path, monkeypatch):
    import film_executable
    import nw05_export
    state = _candidate_control(tmp_path, monkeypatch)
    request, _ = _candidate_sealed(state, monkeypatch)
    args = _candidate_gate_args(state, request)
    monkeypatch.setattr(film_executable, "_check_windows", lambda: None)
    monkeypatch.setattr(film_executable.nw03_compiler, "resolve_dxc", lambda _: state.dxc)
    class NativeBoundary(RuntimeError):
        pass
    calls = []
    def boundary(*args, **kwargs):
        calls.append(args)
        raise NativeBoundary("no native operation in portable gate control")
    monkeypatch.setattr(film_executable, "_configure_and_build", boundary)
    def link(candidate=request):
        return film_executable.link(args["graph"], args["output"], args["assets"], build_directory=args["build"],
            export_options=args["options"], report_path=None, _prepared_assets=args["prepared"],
            _candidate_prepared_request=candidate)
    with pytest.raises(NativeBoundary):
        link()
    with pytest.raises(nw05_export.ExportError, match="hosted production route"):
        link(None)  # workflow_dispatch alone never admits prepared inputs.
    monkeypatch.setenv("ALLOW_PREPARED_ASSETS", "true")
    with pytest.raises(nw05_export.ExportError, match="hosted production route"):
        link(None)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    monkeypatch.setenv("GITHUB_REF", "refs/heads/main")
    with pytest.raises(NativeBoundary):
        link(None)  # The genuine main predicate and code path are unchanged.
    with pytest.raises(ValueError, match="actual hosted candidate route"):
        link()  # A candidate request cannot use the main alternative.
    monkeypatch.setenv("GITHUB_REF", "refs/heads/foreign")
    with pytest.raises(nw05_export.ExportError, match="hosted production route"):
        link(None)
    monkeypatch.setenv("GITHUB_ACTIONS", "false")
    with pytest.raises(ValueError, match="actual hosted candidate route"):
        link()
    assert len(calls) == 2 and not args["output"].exists()


def test_candidate_link_rechecks_preparation_before_publication(tmp_path, monkeypatch):
    import film_executable
    for mutate in (False, True):
        with monkeypatch.context() as patch:
            state = _candidate_control(tmp_path / ("mutated" if mutate else "stable"), patch)
            request, _ = _candidate_sealed(state, patch)
            args = _candidate_gate_args(state, request)
            args["output"].parent.mkdir()
            args["output"].write_bytes(b"old published executable")
            patch.setattr(film_executable, "_check_windows", lambda: None)
            patch.setattr(film_executable.nw03_compiler, "resolve_dxc", lambda _: state.dxc)
            package = (args["prepared"] / "film.nwp").read_bytes()
            patch.setattr(film_executable.film_pe, "embedded_package", lambda _: package)
            patch.setattr(film_executable.nwp_package, "decode_package", lambda *a, **k:
                          SimpleNamespace(audio_song=b"neutral compiled score"))
            seen = []
            def build(*unused, **kwargs):
                seen.append("bounded synthetic build boundary")
                kwargs["build"].mkdir()
                (kwargs["build"] / "nw_film_player.exe").write_bytes(b"synthetic new PE")
            def verify_native(command, **kwargs):
                seen.append("bounded synthetic native-asset boundary")
                if mutate:
                    (args["prepared"] / "film_assets.h").write_bytes(b"changed during link")
                meta = delivery.read(args["prepared"] / "composition.json")
                return (f"NW_FILM_PACKAGE_SHA256={meta['package_sha256']} NW_FILM_SCORE_SHA256={meta['score_sha256']} "
                        "NW_FILM_ASSETS=verified cues:1 titles:0 score_end:12000 presentation_end:12000")
            patch.setattr(film_executable, "_configure_and_build", build)
            patch.setattr(film_executable, "_run", verify_native)
            def link():
                return film_executable.link(args["graph"], args["output"], args["assets"], build_directory=args["build"],
                    export_options=args["options"], report_path=None, _prepared_assets=args["prepared"],
                    _candidate_prepared_request=request)
            if mutate:
                with pytest.raises(ValueError, match="foreign or incomplete preparation result"):
                    link()
                assert args["output"].read_bytes() == b"old published executable" and not args["assets"].exists()
            else:
                assert link()["native_assets_verified"] is True
                assert args["output"].read_bytes() == b"synthetic new PE"
            assert len(seen) == 2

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


def test_owned_stencil_demand_cannot_admit_written_record_before_peer_retirement(tmp_path):
    if sys.platform != "linux":
        return
    import os
    from ci.linux_owned import Command, LinuxOwner
    observed = []
    late = tmp_path / "late"
    late.mkdir()
    peer = tmp_path / "peer"
    peer.mkdir()
    argv = [sys.executable,"-c",(
        "from pathlib import Path; import os,subprocess,sys,time;"
        "p = subprocess.Popen([sys.executable,'-c','import time; time.sleep(20)']);"
        "Path('descendant').write_text(str(p.pid));Path('stencil-demand.json').write_text('partial');"
        "time.sleep(20)")]
    healthy = [sys.executable,"-c","from pathlib import Path; Path('stencil-demand.json').write_bytes(b'complete')"]
    began = time.monotonic()
    owner = LinuxOwner(2,.3)
    with pytest.raises(RuntimeError,match="late-demand: work deadline exceeded"):
        owner.run([Command("late-demand",argv,late,dict(os.environ),.75,lambda:observed.append("late")),
                   Command("healthy-demand",healthy,peer,dict(os.environ),1.5,
                           lambda:observed.append((peer/"stencil-demand.json").read_bytes()))],workers=2)
    assert observed == [b"complete"] and (late/"stencil-demand.json").read_text() == "partial"
    with pytest.raises(ProcessLookupError):
        os.kill(int((late/"descendant").read_text()),0)
    assert time.monotonic()-began < 2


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
    anchors = {"id": "42", "archive": "5" * 64}
    packet = tmp_path / anchors["id"]
    production = packet / "production"
    for slug in local.SLUGS:
        folder = production / slug
        folder.mkdir(parents=True)
        delivery.save(folder / delivery.production.RECEIPT, {"target": slug})
    ctx = dict(CTX, plan_id="a" * 64)
    candidate = {"role": delivery.service.LOCAL_PR_ROLE, "pr": "228", "source_ref": "refs/heads/topic", "base": "b" * 40}
    index = dict(ctx, production=candidate, files=[], pair=local.PAIR)
    delivery.save(packet / local.INDEX, index)
    anchors["index"] = delivery.sha(packet / local.INDEX)
    (packet / "pair").mkdir()
    monkeypatch.setattr(local, "verify", lambda *args: index)
    observed = []
    monkeypatch.setattr(delivery, "verify_packet_metadata", lambda p, c, binding, root, pins, end: observed.append(binding))
    script = """
import json, os, sys, time
from pathlib import Path
import solid_surface_shader_verify as replay
import film_local_delivery as delivery
request = Path(sys.argv[1])
mode = sys.argv[3]
initial = request.read_bytes()
row = json.loads(initial)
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
def authenticate(ctx, candidate):
    assert ctx == row['context'] and ctx['repository'] == 'Bateriusz/nodewerk'
    assert candidate == row['candidate']
delivery.require_candidate_worker = authenticate
import nw03_compiler as compiler
from contextlib import nullcontext
def helper(path, scratch, *, expected_hash):
    assert path == folder / 'nw_graph_cli' and scratch == folder
    assert delivery.sha(path) == expected_hash
    assert mode == "verify-candidate", "no-demand preparation must not run golden helper"
    return nullcontext()
compiler._verified_nw02_executable = helper
def gallery(pair, deadline):
    assert replay._shared_archive_bytes(cache) == data
    assert pair.name == 'pair'
    (work / 'gallery-live').touch()
    return {'distinct_compiles': 5, 'matched_slots': 8}
delivery.pair_replay = gallery
delivery.candidate_targets = lambda ctx, slugs, **kwargs: [{'id':'sample.'+slugs[0]}]
delivery.production.verify_sources = lambda *_: None
def prepare_source(target, root, profile, authority, *, helper_scope):
    assert mode == "prepare-candidate-demand" and root.name == row['target']
    assert authority['plan'] == row['context']['plan_id']
    assert authority['artifact'] == {'id':'42','sha256':'5'*64,'index_sha256':row['index']}
    return {'authority':authority,'extent':profile['extent'],'demand':None}
delivery.production._profile_stencil_demand = prepare_source
def verify_film(ctx, candidate, root, target, deadline, *, sampled_allowance, artifact):
    assert replay._shared_archive_bytes(cache) == data
    assert artifact == {'id':'42','sha256':'5'*64,'index_sha256':row['index']}
    if row['target'] == sys.argv[2]:
        while not (work / 'gallery-live').is_file():
            assert time.monotonic() < deadline
            time.sleep(.01)
    return {'target':target['id'],'receipt':row['input']}, None
delivery.verify_candidate_film = verify_film
for value in (None, '', 'A'*64):
    bad = dict(row)
    if value is None:
        del bad['archive']
    else:
        bad['archive'] = value
    request.write_text(json.dumps(bad))
    try:
        delivery.verify_candidate_worker(request)
    except ValueError as error:
        assert 'invalid verifier worker request' in str(error), error
    else:
        raise AssertionError('missing or noncanonical archive digest accepted')
request.write_bytes(initial)
delivery.verify_candidate_worker(request,prepare=mode == "prepare-candidate-demand")
if mode == "verify-candidate":
    assert json.loads((folder / 'result.json').read_bytes())['archive'] == '5'*64
else:
    record = json.loads((folder / delivery.production.DEMAND_RECORD).read_bytes())
    assert record['prepared']['authority']['plan'] == row['context']['plan_id']
"""
    monkeypatch.setenv("PYTHONPATH", str(ROOT / "tools/ci"))
    monkeypatch.setattr(delivery, "worker_command", lambda mode, request:
                        [sys.executable, "-c", script, str(request), local.SLUGS[-1], mode])
    delivery.verify_candidate_packet(ctx, candidate, packet, anchors, tmp_path, time.monotonic() + 300)
    assert len(observed) == 1 and observed[0]["production"] == candidate
    assert [row["target"] for row in observed[0]["demos"]] == ["sample." + slug for slug in local.SLUGS]
    work = tmp_path / "candidate-verifier"
    assert (work / "downloads").read_bytes() == b"1"
    candidate_folder = work / local.SLUGS[0]
    request_raw = (candidate_folder / "request.json").read_bytes()
    candidate_row = delivery.read(candidate_folder / "request.json")
    prepared = delivery.production.receive_profile_stencil_demand(
        candidate_folder,request_raw,
        delivery._candidate_profile_authority(ctx,"sample."+local.SLUGS[0],candidate_row["input"],
                     {"id":anchors["id"],"sha256":anchors["archive"],"index_sha256":anchors["index"]}),
        delivery.production.PROFILES[0])
    with pytest.raises(ValueError,match="foreign parent-authenticated FHD demand"):
        delivery.check_worker_result(candidate_folder,candidate_row,[],prepared={
            **prepared,"authority":{**prepared["authority"],"plan":"f"*64}})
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
    # This control owns setup ordering; the fixed-source guards have separate neutral controls.
    monkeypatch.setattr(delivery, "calibration_preflight", lambda _: local.source.calibration_identity())
    roster = {local.source.SOURCE: "1" * 40, local.source.CALIBRATION: local.source.CALIBRATION_BLOB}
    monkeypatch.setattr(focused_native_setup, "tracked_inputs", lambda _: list(roster))
    monkeypatch.setattr(common_reader_transfer, "source_objects", lambda _: dict(roster))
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
    candidate = dict(role=delivery.service.LOCAL_PR_ROLE,pr="228",source_ref="refs/heads/topic-theta-rgt1",base="b"*40)
    targets = [dict(id="sample."+slug,slug=slug,kind="sample",shipping_role=delivery.production.FILM_ROLE,
                    variant_roles=["common"],inputs={"graph":dict(name="graph.nwgraph",blob="3"*40,role="graph")})
               for slug in local.SLUGS]
    cfg = {"fixture":"toolchain"}
    monkeypatch.setattr(delivery,"candidate_targets",lambda ctx:targets)
    monkeypatch.setattr(release_sample_delivery,"toolchain",lambda *a:cfg)
    seen, bound = [], []
    def verify_sources(repo,target,folder):
        assert (folder/"source/graph.nwgraph").read_bytes()==target["id"].encode()
    def verify_facts(facts,*args):
        assert facts=={"fixture":True}
    # Model the mandatory candidate replay even when the real compiler is stubbed.
    slots = [(641, 601), (642, 602), (643, 603), (654, 606), (655, 607)]
    hashes = dict.fromkeys(("hlsl_sha256", "windows_dxil_sha256", "linux_dxil_sha256",
                            "canonical_ir_sha256"), "d"*64)
    graph_sha = "7fd7aed1d552c94b23c866ec27e264731d7b8edbebabda9a25d539a2a440cdc0"
    def theta_proof():
        records = [dict(slot=slot, local_slot=local_slot, root=2, table=3,
                        entry="RetainedV12ProceduralGeometryTableCS", family="fixture",
                        group=[64,1,1], target="cs_6_0", occurrences=[[7,graph_sha]],
                        expected_program=i, **hashes) for i,(slot,local_slot) in enumerate(slots)]
        return dict(extent=[1920,1080], source="sha256:v1:6df33d44f869f61ab8db1404ea3fdcb7c8a1b809957a3a83073d1dce506379d6", records=records,
                    metrics=dict(distinct_compiles=len(records), matched_slots=len(records),
                                 peak_single_tool_rss_kib=1, wall_seconds_since_first_replay=1),
                    seconds=1)
    def verify_film(target,folder,profile,row,**kwargs):
        assert profile==delivery.production.PROFILES[0] and row=={"fixture":True}
        seen.append(target["id"])
        bound.append(kwargs["replay_authority"].get("artifact"))
        if target["id"] == "sample.theta":
            return theta_proof()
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
    assert bound == [None]*4
    assert delivery.tripod_candidate(candidate, "sample.theta")
    assert not delivery.tripod_candidate(candidate, "sample.candytron")
    for ref in ("refs/heads/topic", "refs/heads/topic-theta-rgt1-extra", "refs/tags/topic-theta-rgt1"):
        assert not delivery.tripod_candidate(dict(candidate, source_ref=ref), "sample.theta")
    row = dict(candidate=candidate, context=ctx, target="theta", role="FHD", input="1"*64,
               artifact="1234", archive="a"*64, index="b"*64)
    authority = delivery._candidate_profile_authority(ctx, "sample.theta", row["input"],
        dict(id=row["artifact"], sha256=row["archive"], index_sha256=row["index"]))
    joined = tmp_path / "joined"
    joined.mkdir()
    def join(proof):
        delivery.save(joined / "result.json", dict(row, proof=proof,
                      demo=dict(target="sample.theta", receipt=row["input"])))
        return delivery.check_worker_result(joined, row, [joined / "sampled-clock.json"],
            prepared=dict(authority=authority, demand=None))
    with pytest.raises(ValueError, match="missing Theta replay"):
        join(None)
    for change in (dict(local_slot=602), dict(occurrences=[[8,graph_sha]]),
                   dict(occurrences=[[7,"a"*64]]),
                   dict(entry="RetainedV12ProceduralGeometryCS")):
        bad = theta_proof()
        bad["records"][0].update(change)
        with pytest.raises(ValueError, match="missing or unexpected Theta table replay"):
            join(bad)
    for change in (dict(source="sha256:v1:"+"c"*64), dict(extent=[1280,720])):
        with pytest.raises(ValueError, match="missing or unexpected Theta table replay"):
            join(dict(theta_proof(), **change))
    with monkeypatch.context() as replay:
        import retained_sampling_shader_verify
        replay.setattr(retained_sampling_shader_verify, "sampled_usage", lambda accounts: (1, False))
        (joined / "sampled-clock.json").touch()
        _, roles = join(theta_proof())
        assert roles[delivery.production.RETAINED_SAMPLING_PROGRAMS] == dict(
            slots=slots, authority=authority, proof_sha256=delivery.production.digest(theta_proof()))
    import shutil
    shutil.rmtree(joined)
    last = slots.pop()
    with pytest.raises(ValueError, match="missing or unexpected Theta table replay"):
        reopen()
    slots.append(last)
    import shutil
    artifact = {"id":"1234","sha256":"a"*64,"index_sha256":"b"*64}
    packet = tmp_path / artifact["id"]
    packet.mkdir()
    product = packet / "production"
    product.mkdir()
    for slug in local.SLUGS:
        shutil.copytree(tmp_path / slug,product / slug)
    checks = []
    def check(root, identity, deadline):
        assert root == packet and identity == artifact["index_sha256"]
        checks.append(identity)
        return dict(ctx,production=candidate)
    with monkeypatch.context() as sealed:
        sealed.setattr(local,"verify",check)
        bound.clear()
        assert delivery.verify_candidate_films(ctx,candidate,product,time.monotonic()+10,
                    authenticated_artifact=artifact)["production"] == candidate
        assert len(checks) == 2 and bound == [artifact]*4
        with pytest.raises(ValueError,match="original packet root"):
            delivery.verify_candidate_films(ctx,candidate,product,time.monotonic()+10,
                    authenticated_artifact={**artifact,"id":"1235"})
    shutil.rmtree(packet)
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
