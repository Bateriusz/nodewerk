"""Shipping contracts with explicit portable and pinned Windows scopes.

Synthetic PE/DXIL are codec fixtures only. The separately selected Windows test
uses the real exporter, linker and CPU-only native package checker; it does not
render frames, qualify physical hardware or publish production downloads.
"""
from copy import deepcopy
from dataclasses import replace
import base64
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
from types import SimpleNamespace
import zlib

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools/ci"), str(ROOT / "tools")]
import production_distribution as shipping
import nw03_compiler as compiler
import nw05_export as exporter
import nw13_film as native_film
import nw13_history as history
import nw20_whole_film as whole
import nwp_package as nwp
import release_samples as rs
from test_nw03_package_contract import make_dxil_container
from test_nw20_cube_delivery import pe


@pytest.fixture
def event(monkeypatch):
    values = {"GITHUB_SHA": rs.git(ROOT, "rev-parse", "HEAD").decode().strip(),
              "GITHUB_REPOSITORY": "Bateriusz/nodewerk", "GITHUB_RUN_ID": "53001",
              "GITHUB_RUN_ATTEMPT": "2", "GITHUB_EVENT_NAME": "push", "GITHUB_REF": "refs/heads/main"}
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    return values


@pytest.fixture
def plan(event):
    return shipping.make_plan(ROOT)


def test_complete_catalog_three_profiles_and_exact_attempt(plan, monkeypatch):
    native_catalog, _, cube = shipping.production_targets.resolve([], ROOT, plan["source"])
    samples = rs.catalog(ROOT, plan["source"])
    expected_ids = ({t["id"] for t in native_catalog} | ({cube["id"]} if cube else set()) |
                    {"sample." + slug for slug, item in samples.items()
                     if slug not in rs.FIXTURES and item.get("fixture_only") is not True})
    assert {t["id"] for t in plan["targets"]} == expected_ids
    native = [t for t in plan["targets"] if t["kind"] == "native"]
    assert {t["id"] for t in native} == {t["id"] for t in native_catalog}
    assert {t["id"] for t in plan["targets"] if t["kind"] == "film"} == ({cube["id"]} if cube else set())
    assert all(t["variant_roles"] == list(shipping.NATIVE_ARMS) and
               t["shipping_role"] == shipping.NATIVE_ROLE for t in native)
    assert {tuple(p["extent"]) for p in plan["profiles"]} == {(1920,1080), (2560,1440), (3840,2160)}
    assert plan["matrix"] == {"include": [{"id": t["id"], "artifact_key": t["artifact_key"]} for t in plan["targets"]]}
    shipping.validate_plan(plan, ROOT)
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "3")
    with pytest.raises(ValueError, match="run/attempt"):
        shipping.validate_plan(plan, ROOT)


@pytest.mark.parametrize("key,value", [
    ("GITHUB_EVENT_NAME", "pull_request"), ("GITHUB_EVENT_NAME", "workflow_dispatch"),
    ("GITHUB_REF", "refs/heads/task"), ("GITHUB_SHA", "HEAD"),
    ("GITHUB_RUN_ID", "0"), ("GITHUB_RUN_ATTEMPT", "1;echo bad"),
    ("GITHUB_REPOSITORY", "../foreign"),
])
def test_production_event_identity_fails_closed(event, key, value):
    with pytest.raises(ValueError):
        shipping.make_plan(ROOT, {**event, key: value})


@pytest.mark.parametrize("mutation", [
    lambda p: p["targets"].pop(),
    lambda p: p["profiles"].pop(),
    lambda p: p["targets"][0]["inputs"].pop(next(iter(p["targets"][0]["inputs"]))),
    lambda p: p["targets"][0].update(graph_authority="authored-graph-with-reference-only-scene-and-geometry"),
    lambda p: p["matrix"]["include"][0].update(id="../escape"),
    lambda p: p["toolchain"].update(windows_powershell="7"),
])
def test_resealed_plan_cannot_change_catalog_or_source(plan, mutation):
    changed = deepcopy(plan)
    mutation(changed)
    changed["id"] = shipping.digest({k: v for k, v in changed.items() if k != "id"})
    with pytest.raises(ValueError, match="exact source"):
        shipping.validate_plan(changed, ROOT)


def test_sample_enrollment_includes_public_only(monkeypatch, plan):
    fixture = rs.catalog(ROOT)[rs.FIXTURE]
    public = {**fixture, "graph": "samples/theta/theta.nwgraph"}
    monkeypatch.setattr(rs, "catalog", lambda *_: {rs.FIXTURE: fixture, "theta": public,
                                                  "some-future-fixture": {**public, "fixture_only": True}})
    catalog = shipping.catalog(ROOT, plan["source"])
    samples = [t for t in catalog if t["kind"] == "sample"]
    assert [t["id"] for t in samples] == ["sample.theta"]
    assert samples[0]["inputs"] == public["inputs"]


def test_shared_preparation_is_bound_to_plan_attempt_and_exact_inventory(plan, tmp_path, monkeypatch):
    from ci import release_inputs
    root = tmp_path / "preparation"
    producer=tmp_path/"producer"
    consumer=tmp_path/"consumer"
    vc=consumer/"vc"
    bin_dir=vc/"bin/Hostx64/x64"
    producer.mkdir(); bin_dir.mkdir(parents=True)
    names={"CMAKE_COMMAND":"cmake.exe","CMAKE_CXX_COMPILER":"cl.exe","CMAKE_LINKER":"link.exe",
           "CMAKE_MAKE_PROGRAM":"ninja.exe","NW_DXC_EXECUTABLE":"dxc.exe",
           "CMAKE_TOOLCHAIN_FILE":"msvc-x64.cmake"}
    for key,name in names.items():
        data=(ROOT/"cmake/toolchains"/name).read_bytes() if key=="CMAKE_TOOLCHAIN_FILE" else name.encode()
        for directory in (producer,bin_dir):
            (directory/name).write_bytes(data); (directory/name).chmod(0o755)
    monkeypatch.setenv("VCToolsInstallDir",str(vc))
    monkeypatch.setenv("PATH",str(bin_dir)+os.pathsep+os.environ["PATH"])
    cache="".join(f"{key}:STRING={value}\n" for key,value in release_inputs.EXPECTED.items())
    cache+="".join(f"{key}:FILEPATH={producer/name}\n" for key,name in names.items())
    (producer/"CMakeCache.txt").write_text(cache)
    signature=release_inputs.configuration(producer)
    for relative,raw in ((release_inputs.MEMBERS[0],b"MZtemplate"),
         (release_inputs.MEMBERS[1],b"compute header"),(release_inputs.MEMBERS[2],b"display header"),
         (release_inputs.SHARED_DIGEST,b"MZhelper"),("CMakeCache.txt",cache.encode()),
         ("cmake.sha256",rs.sha(b"cmake.exe").encode()),("release-signature.json",shipping.encode(signature))):
        shipping.write_new(root,relative,raw)
    receipt = {"version": 1, "role": shipping.SHARED_ROLE, "plan": plan["id"],
               **{key: plan[key] for key in ("source", "tree", "repository", "run", "attempt")},
               "toolchain": plan["toolchain"], "build_facts": signature,
               "files": shipping.inventory(root)}
    raw = shipping.encode(receipt)
    shipping.write_new(root, "preparation.json", raw)
    digest = rs.sha(raw)

    assert shipping.authenticate_preparation(plan, root, digest) == receipt
    work=tmp_path/"consumer-work"
    work.mkdir()
    dxc=bin_dir/"dxc.exe"
    installed=shipping.install_shared_preparation(plan,root,work,digest,dxc)
    assert release_inputs.configuration(installed)==signature
    assert str(producer) not in (installed/"CMakeCache.txt").read_text()
    assert release_inputs.cache_entries(installed)["CMAKE_COMMAND"][1]==(bin_dir/"cmake.exe").as_posix()
    for relative in (*release_inputs.MEMBERS,release_inputs.SHARED_DIGEST):
        assert (installed/relative).read_bytes()==(root/relative).read_bytes()
    # Authentic receipt and all producer paths remain unchanged; both stock
    # consumer entry points must reject the local tool before doing any work.
    with monkeypatch.context() as m:
        m.setattr(shipping,"os",SimpleNamespace(name="nt",environ=os.environ))
        for tool in ("cl.exe","link.exe","dxc.exe","ninja.exe","cmake.exe"):
            path=bin_dir/tool
            path.write_bytes(b"changed")
            for kind in ("native","film"):
                target=next(t for t in plan["targets"] if t["kind"]==kind)
                out=tmp_path/("invalid-"+tool+"-"+kind)
                with pytest.raises(ValueError,match="activated consumer tools"):
                    shipping.build(plan,target["id"],out,dxc,owned=True,shared=root,shared_digest=digest)
                assert not (out/shipping.RECEIPT).exists()
            path.write_bytes(tool.encode())
    with pytest.raises(ValueError, match="authenticated producer"):
        shipping.authenticate_preparation(plan, root, "0" * 64)
    (root / "nw_graph_cli.exe").write_bytes(b"MZchanged")
    with pytest.raises(ValueError, match="inventory differs"):
        shipping.authenticate_preparation(plan, root, digest)
    (root / "nw_graph_cli.exe").write_bytes(b"MZhelper")
    changed = {**receipt, "attempt": "9"}
    changed_raw = shipping.encode(changed)
    (root / "preparation.json").write_bytes(changed_raw)
    with pytest.raises(ValueError, match="source/run/attempt/role"):
        shipping.authenticate_preparation(plan, root, rs.sha(changed_raw))


@pytest.mark.parametrize("owned", [False, True])
def test_prepare_shared_stages_before_cleanup_and_preserves_owned_failure_scratch(
        plan, tmp_path, monkeypatch, owned):
    from ci import release_inputs, runner_budget
    monkeypatch.setattr(shipping, "os", SimpleNamespace(name="nt", environ=os.environ))
    monkeypatch.setenv("GITHUB_ACTIONS", "true" if owned else "false")
    import time
    monkeypatch.setenv("NW_PREPARE_HARD_END",str(time.monotonic()+500))
    monkeypatch.setattr(runner_budget,"hosted_build_slots",lambda:2)
    def stage_command(owner,family,name,cmd,repo,slots,phase):
        assert owner.hard_end==float(os.environ["NW_PREPARE_HARD_END"])
        assert owner.work_end+20<=owner.hard_end
        shipping._preparation_stage(Path(cmd[cmd.index("--request")+1]),cmd[-1],repo)
    monkeypatch.setattr(shipping,"_owned_production_command",stage_command)
    cmake=tmp_path/"cmake.exe"
    cmake.write_bytes(b"CMake")
    cache="CMAKE_COMMAND:FILEPATH="+str(cmake)+"\n"
    if owned:
        import io
        from ci import wait_oracle
        from email.utils import formatdate
        from datetime import datetime, timezone
        clock=[50000.]
        beginning=1700000000
        env={**os.environ,"GITHUB_JOB":"prepare","RUNNER_NAME":"test runner","RUNNER_OS":"Windows","GH_TOKEN":"fixture"}
        row={"id":123,"name":"prepare","status":"in_progress","conclusion":None,
             "head_sha":plan["source"],"run_id":int(plan["run"]),"run_attempt":int(plan["attempt"]),
             "runner_name":env["RUNNER_NAME"],"started_at":datetime.fromtimestamp(beginning,timezone.utc).isoformat()}
        class Response(io.BytesIO):
            headers={"Date":formatdate(beginning+60,usegmt=True)}
        count=[1]
        def urlopen(request,timeout):
            assert "/attempts/"+plan["attempt"]+"/jobs" in request.full_url and timeout<=20
            clock[0]+=2
            return Response(json.dumps({"jobs":[row]*count[0],"total_count":count[0]}).encode())
        with monkeypatch.context() as m:
            m.setattr(wait_oracle,"urlopen",urlopen)
            m.setattr(wait_oracle,"_bounded_open",lambda req,timeout,end:wait_oracle.urlopen(req,timeout))
            m.setattr(time,"monotonic",lambda:clock[0])
            m.setattr(time,"time",lambda:beginning+60)
            assert shipping.preparation_cutoff(env)==50000+1200-61-120
            row["runner_name"]="foreign"
            with pytest.raises(ValueError,match="identity"):shipping.preparation_cutoff(env)
            row["runner_name"]=env["RUNNER_NAME"]
            Response.headers["Age"]="1"
            with pytest.raises(ValueError,match="cached"):shipping.preparation_cutoff(env)
            Response.headers.pop("Age")
            Response.headers["Date"]=formatdate(beginning,usegmt=True)
            with pytest.raises(ValueError,match="stale"):shipping.preparation_cutoff(env)
            Response.headers["Date"]=formatdate(beginning+60,usegmt=True)
            count[0]=0
            with pytest.raises(ValueError,match="ambiguous"):shipping.preparation_cutoff(env)
    builds, staged = [], []

    def build(repo, work, dxc, owner=None, *, measure=True):
        tree = work / "release-template"
        tree.mkdir()
        (tree / "CMakeCache.txt").write_bytes(cache.encode("utf-8"))
        (tree / "template.bin").write_bytes(b"template")
        builds.append(tree)
        return tree, {"effective": {}, "tools": {}}

    def stage(tree, out, *, shared_digest):
        assert shared_digest and tree.is_dir()
        assert (tree / "CMakeCache.txt").read_text(encoding="utf-8") == cache
        assert (tree / "template.bin").read_bytes() == b"template"
        staged.append(tree)
        shipping.write_new(out, "release-signature.json", b"{}")
        shipping.write_new(out, "payload.bin", b"payload")

    monkeypatch.setattr(shipping, "_build_release_template", build)
    monkeypatch.setattr(release_inputs, "stage", stage)
    dxc = tmp_path / "dxc.exe"
    dxc.write_bytes(b"dxc")
    out = tmp_path / "prepared"
    receipt = shipping.prepare_shared(plan, out, dxc, owned=owned)
    assert staged == builds and not builds[0].exists()
    assert receipt["role"] == shipping.SHARED_ROLE
    assert (out / "CMakeCache.txt").read_bytes() == cache.encode()

    if owned:
        # Expiry inside a slow final rename must not leave the upload path.
        with monkeypatch.context() as m:
            clock=[time.monotonic()]
            end=clock[0]+300
            m.setenv("NW_PREPARE_HARD_END",str(end))
            owner_type=runner_budget.OwnedBuilds
            m.setattr(runner_budget,"OwnedBuilds",lambda *a,**kw:owner_type(*a,clock=lambda:clock[0],**kw))
            rename=Path.rename
            def during_promotion(path,dest):
                result=rename(path,dest)
                if Path(dest).name=="late-promotion":clock[0]=end
                return result
            m.setattr(Path,"rename",during_promotion)
            with pytest.raises(ValueError,match="during promotion"):
                shipping.prepare_shared(plan,tmp_path/"late-promotion",dxc,owned=True)
            assert not (tmp_path/"late-promotion").exists()
        def unretired(owner,family,name,cmd,repo,slots,phase):
            if name.endswith("-retire"):
                raise RuntimeError("retirement unconfirmed")
            stage_command(owner,family,name,cmd,repo,slots,phase)
        with monkeypatch.context() as m:
            m.setattr(shipping,"_owned_production_command",unretired)
            with pytest.raises(RuntimeError,match="retirement unconfirmed"):
                shipping.prepare_shared(plan,tmp_path/"unretired",dxc,owned=True)
        assert not (tmp_path/"unretired").exists()
        with monkeypatch.context() as m:
            m.setenv("NW_PREPARE_HARD_END",str(time.monotonic()+5))
            with pytest.raises(ValueError,match="cutoff"):
                shipping.prepare_shared(plan,tmp_path/"exhausted",dxc,owned=True)
        assert not (tmp_path/"exhausted").exists()
    failed_builds = []

    def failing_build(repo, work, dxc, owner=None, *, measure=True):
        tree = work / "release-template"
        tree.mkdir()
        (tree / "CMakeCache.txt").write_text(cache, encoding="utf-8")
        failed_builds.append(tree)
        return tree, {"effective": {}, "tools": {}}

    def failing_stage(tree, out, *, shared_digest):
        assert tree.is_dir()
        raise RuntimeError("injected staging failure")

    monkeypatch.setattr(shipping, "_build_release_template", failing_build)
    monkeypatch.setattr(release_inputs, "stage", failing_stage)
    failed_out = tmp_path / "failed-preparation"
    with pytest.raises(RuntimeError, match="injected staging failure"):
        shipping.prepare_shared(plan, failed_out, dxc, owned=owned)
    assert failed_builds[0].is_dir() == owned
    assert not failed_out.exists()


def test_real_public_samples_preserve_catalog_and_fixture_exclusions(plan):
    samples = rs.catalog(ROOT, plan["source"])
    public = {slug for slug, item in samples.items()
              if slug not in rs.FIXTURES and item.get("fixture_only") is not True}
    actual = {t["slug"] for t in plan["targets"] if t["kind"] == "sample"}
    assert actual == public
    assert {"debris-village-study", "theta", "candytron-opening", "nw45-stairwell"} <= actual
    assert not actual.intersection(rs.FIXTURES)
    for slug in actual:
        target = shipping.selected(plan, "sample." + slug)
        assert target["inputs"] == samples[slug]["inputs"]
        assert target["graph"] == samples[slug]["graph"]


def _native_projection_preserves_authored_content_and_score(plan, tmp_path, identifier, profile):
    target = shipping.selected(plan, identifier)
    definition, original, derivation = shipping.native_source(ROOT, plan, target)
    graph, audio, evidence = shipping.project_native(ROOT, plan, target, profile, tmp_path)
    before, errors = compiler.parse_graph_text(original.decode(), source_name=definition["graph"])
    assert not errors
    after = compiler.load_graph(graph)
    root, = compiler._reachable_shader_roots(after)
    _, dispatch, _ = native_film.admit_film(after, root)
    assert list(dispatch.extent) == profile["extent"]
    assert evidence["score_sha256"] == rs.sha(audio) and evidence["graph_derivation"] == derivation
    assert evidence["role"] != "production-v1"
    assert set(before.nodes) == set(after.nodes)
    for key in before.nodes:
        left, right = before.nodes[key], after.nodes[key]
        assert left.operator_id == right.operator_id
        assert left.inputs == right.inputs and left.history == right.history
        assert {k: v for k, v in left.params.items() if k != "production"} == {
               k: v for k, v in right.params.items() if k != "production"}
    old = json.loads(before.nodes[root.node_id].params["production"][0])
    new = json.loads(root.params["production"][0])
    old["rendering"].update(width=profile["extent"][0], height=profile["extent"][1], work_profile="production-v1")
    if profile["name"] == "UHD":
        old["rendering"].setdefault("resource_budget", {})["max_surface_bytes"] = nwp.NATIVE_UHD_SURFACE_BYTES
        assert evidence["surface_budget_projection"] == {"max_surface_bytes": nwp.NATIVE_UHD_SURFACE_BYTES}
    else:
        assert evidence["surface_budget_projection"] == {}
    assert old == new
    assert evidence["original_graph_sha256"] == rs.sha(original)


@pytest.mark.parametrize("identifier", [t["id"] for t in shipping.catalog(ROOT, "HEAD")
                                        if t["kind"] == "native" and t["manifest"].startswith("fixtures/")])
@pytest.mark.parametrize("profile", shipping.PROFILES, ids=lambda p: p["name"])
def test_native_projection_preserves_authored_content_and_score(plan, tmp_path, identifier, profile):
    _native_projection_preserves_authored_content_and_score(plan, tmp_path, identifier, profile)


@pytest.mark.parametrize("identifier", [t["id"] for t in shipping.catalog(ROOT, "HEAD")
                                        if t["kind"] == "native" and not t["manifest"].startswith("fixtures/")])
@pytest.mark.parametrize("profile", shipping.PROFILES, ids=lambda p: p["name"])
def test_shipping_native_projection_preserves_authored_content_and_score(plan, tmp_path, identifier, profile):
    _native_projection_preserves_authored_content_and_score(plan, tmp_path, identifier, profile)


@pytest.fixture
def codec_dxc(monkeypatch):
    """Use explicit synthetic compiler bytes for portable lowering tests only."""
    real_validation = compiler.validate_dxil_container
    def validation(data, **_):
        result = real_validation(data, allow_test_container=True)
        return {**result, "is_test_container": False}
    monkeypatch.setattr(compiler, "validate_dxil_container", validation)
    monkeypatch.setattr(compiler, "resolve_dxc", lambda *_: "synthetic-codec-test")
    monkeypatch.setattr(compiler, "query_dxc_version", lambda *_: compiler.load_pinned_dxc_version(ROOT) + ".7")
    def compile_fixture(shader, destination, **_):
        stage, major, minor = shader.target.split("_")
        raw = make_dxil_container(shader_type={"cs": 5, "vs": 1, "ps": 0}[stage],
                                  major=int(major), minor=int(minor))
        Path(destination).parent.mkdir(parents=True, exist_ok=True)
        Path(destination).write_bytes(raw)
        return {"blob": raw, "is_test_container": False, "hlsl_sha256": shader.hlsl_sha256}
    monkeypatch.setattr(compiler, "compile_generated_shader", compile_fixture)


def lower_native(graph, audio, work):
    document = compiler.load_graph(graph)
    optimized = exporter.optimizer.optimize_graph(document)
    if history.read_feedback(document) is not None:
        model, _ = history.build_stateful_package(document, optimized=optimized, allow_test_payloads=False,
            frames_in_flight=2, packaged_checkpoint_ticks=(), dxc_executable="synthetic-codec-test",
            optimization="O2", allow_unpinned_dxc=False, cache_dir=None)
    else:
        _, model, _ = exporter._compile_profile_package(optimized, work / "codec.nwp",
            profile_id=nwp.COMMON_PROFILE_ID, requirements_digest=nwp.COMMON_REQUIREMENTS_DIGEST,
            generation_modes=exporter._generation_mode_map(optimized, exporter.ExportSettings(byte_ceiling=None)),
            dxc_executable="synthetic-codec-test", optimization="O2", cache_dir=None,
            allow_unpinned_dxc=False, allow_test_payloads=False)
    return replace(model, audio_song=audio, flags=model.flags | nwp.AUDIO_EXTENSION_FLAG)


@pytest.mark.parametrize("identifier", ["nw14.hotel_corridor.native"])
@pytest.mark.parametrize("profile", shipping.PROFILES[1:], ids=lambda p: p["name"])
def test_independent_native_relowering_rejects_resealed_scene_and_extent(plan, tmp_path, codec_dxc, identifier, profile):
    _independent_native_relowering_rejects_resealed_scene_and_extent(plan, tmp_path, codec_dxc, identifier, profile)


@pytest.mark.parametrize("identifier", ["nw15.latchkey"])
@pytest.mark.parametrize("profile", shipping.PROFILES[1:], ids=lambda p: p["name"])
def test_shipping_native_relowering_rejects_resealed_scene_and_extent(plan, tmp_path, codec_dxc, identifier, profile):
    _independent_native_relowering_rejects_resealed_scene_and_extent(plan, tmp_path, codec_dxc, identifier, profile)


def _independent_native_relowering_rejects_resealed_scene_and_extent(plan, tmp_path, codec_dxc, identifier, profile):
    graph, audio, _ = shipping.project_native(ROOT, plan, shipping.selected(plan, identifier), profile, tmp_path)
    model = lower_native(graph, audio, tmp_path)
    shipping._reassemble_native(graph, audio, model, tmp_path)
    width = next(p for p in model.parameters if p.name == "nw05.present.width")
    changed = replace(model, parameters=[replace(p, value=(1920).to_bytes(4, "little")) if p == width else p
                                        for p in model.parameters])
    with pytest.raises(ValueError):
        shipping._reassemble_native(graph, audio, changed, tmp_path)
    scene = next(p for p in model.parameters if p.type == "film_scene_v1")
    changed = replace(model, parameters=[replace(p, value=p.value[:-1] + bytes([p.value[-1] ^ 1])) if p == scene else p
                                        for p in model.parameters])
    with pytest.raises(ValueError):
        shipping._reassemble_native(graph, audio, changed, tmp_path)


def test_independent_native_builds_require_all_four_distinct_roots():
    content = {key: "same" for key in ("executable_sha256", "package_sha256", "manifest_file_sha256", "dependency_identities")}
    arms = {name: {"independent_build": name, "content": deepcopy(content)} for name in shipping.NATIVE_ARMS}
    shipping.assert_independent(arms)
    for edit in (lambda a: a.pop("dxr-b"),
                 lambda a: a["fallback"].update(independent_build="common"),
                 lambda a: a["dxr-b"]["content"].update(executable_sha256="foreign")):
        bad = deepcopy(arms)
        edit(bad)
        with pytest.raises(ValueError):
            shipping.assert_independent(bad)


def film_fixture(tmp_path, codec_dxc, plan, target=None):
    """Source-complete films use the ordinary exporter with explicit codec bytes."""
    if target is None:
        target = {"id": "fixture.signal", "kind": "film", "graph": "fixtures/whole_film/signal.nwgraph",
                  "inputs": {}, "artifact_key": "fixture-signal", "shipping_role": shipping.FILM_ROLE, "variant_roles": ["common"]}
        paths = rs.git(ROOT, "ls-tree", "-r", "--name-only", plan["source"], "--", "fixtures/whole_film").decode().splitlines()
        target["inputs"] = {p: {"blob": rs.git(ROOT, "rev-parse", plan["source"] + ":" + p).decode().strip(),
                               "role": "fixture-test-only", "name": p} for p in paths}
    out = tmp_path / "delivery"
    out.mkdir()
    shipping.stage_sources(ROOT, target, out)
    document, film = shipping.read_film(target, out)
    profiles = {}
    for profile in shipping.PROFILES:
        exported = tmp_path / (profile["name"] + "-export")
        report = whole.export(document, exported, dxc="synthetic-codec-test", generic_assets=True,
                              render_profile=profile["render_profile"])
        raw = (exported / "film.nwp").read_bytes()
        image = pe(raw)
        report.update(delivery_state="whole-film-executable", native_assets_verified=True,
                      executable_bytes=len(image), executable_sha256=rs.sha(image))
        for name, value in (("film.nwp", raw), ("nodewerk-player.exe", image), ("composition.json", shipping.encode(report))):
            shipping.write_new(out, profile["name"] + "/" + name, value)
        profiles[profile["name"]] = {"role": shipping.FILM_ROLE, "extent": profile["extent"],
                                    "inbox_imports": [], "shared_build": "shared-film-build"}
    return target, out, profiles


def test_each_film_profile_independently_reopens_package_and_scene(tmp_path, codec_dxc, plan):
    target, out, profiles = film_fixture(tmp_path, codec_dxc, plan)
    for profile in shipping.PROFILES:
        shipping.verify_film(target, out, profile, profiles[profile["name"]])
    # A valid FHD NWP/PE is still invalid in the QHD role, even after changing
    # all self-declared byte/hash fields in the ordinary export report.
    for name in ("film.nwp", "nodewerk-player.exe", "composition.json"):
        shutil.copyfile(out / "FHD" / name, out / "QHD" / name)
    with pytest.raises(ValueError, match="independent lowering"):
        shipping.verify_film(target, out, shipping.PROFILES[1], profiles["QHD"])


def test_public_bunt_three_profiles_reopen_source_and_all_shader_roots(tmp_path, codec_dxc, plan):
    target = shipping.selected(plan, "sample.candytron-opening")
    target, out, profiles = film_fixture(tmp_path, codec_dxc, plan, target)
    for profile in shipping.PROFILES:
        directory = out / profile["name"]
        model = nwp.decode_package((directory / "film.nwp").read_bytes(), allow_dev=False)
        assert {shader.target for shader in model.shaders} == {"cs_6_0", "vs_6_0", "ps_6_0"}
        assert len(model.root_signatures) > 1
        assert len({shader.root_signature_id for shader in model.shaders}) > 1
        shipping.verify_film(target, out, profile, profiles[profile["name"]])
    seal_film_fixture(out, plan, target, profiles)
    assert shipping.verify(plan, target["id"], out)["status"] == "offline-verified"

    # This remains a valid in-bounds viewport and a self-consistent PE/report.
    # Only an independent read of the authored source proves it is wrong.
    directory = out / "UHD"
    model = nwp.decode_package((directory / "film.nwp").read_bytes(), allow_dev=False)
    frame = list(model.frame)
    at = next(i for i, op in enumerate(frame) if op.opcode == "frame.set_viewport_scissor")
    operands = list(frame[at].operands)
    operands[0] = replace(operands[0], value=operands[0].value + 1)
    operands[2] = replace(operands[2], value=operands[2].value - 1)
    frame[at] = replace(frame[at], operands=tuple(operands))
    raw = nwp.encode_package(replace(model, frame=frame))
    image = pe(raw)
    report = shipping.object_json((directory / "composition.json").read_bytes())
    report.update(package_bytes=len(raw), package_sha256=rs.sha(raw),
                  executable_bytes=len(image), executable_sha256=rs.sha(image))
    for name, value in (("film.nwp", raw), ("nodewerk-player.exe", image), ("composition.json", shipping.encode(report))):
        (directory / name).write_bytes(value)
    seal_film_fixture(out, plan, target, profiles)
    with pytest.raises(ValueError, match="independent lowering"):
        shipping.verify(plan, target["id"], out)


def sampled_codec(monkeypatch):
    """Portable source-sensitive fixtures, separate from pinned DXIL replay."""
    from test_nw06_retained_sampled_recipe_controls import source_blob
    import raster_shader_verify

    class CodecReplay:
        def __init__(self, tooling):
            self.tooling = tooling
            self.keys = set()

        def verify(self, *, hlsl, slot, actual_dxil, entry_point, target, thread_group, family):
            raster_shader_verify.role_contract(entry_point, target, thread_group, family)
            assert source_blob(hlsl, target) == actual_dxil
            self.keys.add((hlsl, entry_point, target, tuple(thread_group), family))
            self.tooling.compile_count = len(self.keys)
            self.tooling.checked_slots += 1
            return {"windows_dxil_sha256": rs.sha(actual_dxil)}

    def compile_source_codec(shader, destination, **_):
        raw = source_blob(shader.hlsl, shader.target)
        Path(destination).parent.mkdir(parents=True, exist_ok=True)
        Path(destination).write_bytes(raw)
        return {"blob": raw, "is_test_container": False, "hlsl_sha256": shader.hlsl_sha256}
    monkeypatch.setattr(raster_shader_verify, "RasterShaderReplay", CodecReplay)
    monkeypatch.setattr(compiler, "compile_generated_shader", compile_source_codec)


@pytest.mark.parametrize("slug", ["debris-village-study", "theta"])
def test_public_retained_and_multipart_films_three_profiles_reopen_source(tmp_path, codec_dxc, plan, slug, monkeypatch):
    if slug == "debris-village-study":
        sampled_codec(monkeypatch)
    import nw06_retained_layout as retained_abi
    import nwp_raster
    import nwp_retained
    from test_ci_film_atlas_aliases import pack_atlas

    target = shipping.selected(plan, "sample." + slug)
    target, out, profiles = film_fixture(tmp_path, codec_dxc, plan, target)
    document, film = shipping.read_film(target, out)
    expected_source = {entry["name"] for entry in target["inputs"].values()}
    assert set(shipping.inventory(out / "source")) == expected_source
    for entry in target["inputs"].values():
        assert shipping.blob((out / "source" / entry["name"]).read_bytes()) == entry["blob"]
    declaration = shipping.object_json((out / "source/delivery.json").read_bytes())
    assert {clip.target for clip in film.clips} == set(declaration["children"])
    assert rs.sha(film.score) == declaration["score"]["sha256"] == target["score_sha256"]
    assert film.credit is None and film.end == film.score_end == target["end"]

    for profile in shipping.PROFILES:
        directory = out / profile["name"]
        model = nwp.decode_package((directory / "film.nwp").read_bytes(), allow_dev=False)
        retained = nwp_retained.parse_ownership(model) if nwp_retained.present(model) else None
        raster = nwp_raster.parse_ownership(model, retained) if nwp_raster.present(model, retained) else None
        extent = tuple(profile["extent"])
        assert {shader.target for shader in model.shaders} == {"cs_6_0", "vs_6_0", "ps_6_0"}
        if slug == "debris-village-study":
            bank, = retained.banks
            assert bank.version == 4
            assert (bank.width, bank.height) == extent
            sidecars = [p for p in model.parameters if p.type == "retained_geometry_recipe_v1"]
            assert len(sidecars) == 3 and {p.parameter_id for p in sidecars} <= bank.resources
            cameras = [r for r in model.resources if r.resource_id in bank.resources
                       and r.pass_family == retained_abi.V4_SURFACE and r.binding_slot in (2, 3)]
            assert {r.binding_slot for r in cameras} == {2, 3}
            assert all((r.width, r.height, r.size_bytes) == (*extent, 4 * extent[0] * extent[1]) for r in cameras)
            assert film.clips[-1].target == "retained-facades.nwgraph"
            assert len(retained.body_spans) == 1 and raster is None
        else:
            assert retained is None
            assert raster.part_table_ids and any(bank.parts for bank in raster.banks)
            assert all((bank.width, bank.height) == extent for bank in raster.banks)
            # The real authored artwork is a full-screen constant mask. This
            # independent source expansion proves every stored pixel, timing,
            # fade, rectangle and offset without calling the atlas builder.
            rows = []
            for title in film.titles:
                art = title.asset
                pixels = zlib.decompress(base64.b64decode(art["mask"], validate=True))
                assert art["extent"] == [16, 9] and art["center"] == [0, .5] and art["size"] == [1, 1]
                assert pixels == b"\xff" * (16 * 9)
                rows.append((title.start, title.end, title.fade_in, title.fade_out,
                             (0, 0, *extent), b"\xff" * (extent[0] * extent[1])))
            assert len(rows) == 3
            aliases = None if profile["name"] == "FHD" else {1: 0, 2: 0}
            expected = pack_atlas(rows, extent, score=film.score_end, aliases=aliases)
            atlas = next(p.value for p in model.parameters if p.type == "film_overlay_v1")
            assert atlas == expected
            assert len(atlas) == {"FHD": 6220948, "QHD": 3686548, "UHD": 8294548}[profile["name"]]
        replay = shipping.verify_film(target, out, profile, profiles[profile["name"]])
        if slug == "debris-village-study":
            assert replay["metrics"]["distinct_compiles"] == 141
            assert replay["metrics"]["matched_slots"] == 220
            assert [r["entry"] for r in replay["records"] if r["local_slot"] == 828] == ["RetainedImageWorkCS"]
    seal_film_fixture(out, plan, target, profiles)
    assert shipping.verify(plan, target["id"], out)["status"] == "offline-verified"


def test_public_stairwell_three_profiles_reopen_source(tmp_path, codec_dxc, plan, monkeypatch):
    # This explicit source/codec exercise uses synthetic containers. Keep its
    # actual-program predicate source-sensitive without claiming native DXIL.
    from test_ci_point_shadow_programs import CodecReplay, codec_blob
    import solid_surface_shader_verify
    monkeypatch.setattr(solid_surface_shader_verify, "SolidSurfaceReplay", CodecReplay)
    def compile_source_codec(shader, destination, **_):
        raw = codec_blob(shader.hlsl, shader.entry_point)
        Path(destination).parent.mkdir(parents=True, exist_ok=True)
        Path(destination).write_bytes(raw)
        return {"blob": raw, "is_test_container": False, "hlsl_sha256": shader.hlsl_sha256}
    monkeypatch.setattr(compiler, "compile_generated_shader", compile_source_codec)
    target = shipping.selected(plan, "sample.nw45-stairwell")
    target, out, profiles = film_fixture(tmp_path, codec_dxc, plan, target)
    _, film = shipping.read_film(target, out)
    assert set(shipping.inventory(out / "source")) == {entry["name"] for entry in target["inputs"].values()}
    for entry in target["inputs"].values():
        assert shipping.blob((out / "source" / entry["name"]).read_bytes()) == entry["blob"]
    declaration = shipping.object_json((out / "source/delivery.json").read_bytes())
    assert {clip.target for clip in film.clips} == set(declaration["children"])
    assert rs.sha(film.score) == declaration["score"]["sha256"] == target["score_sha256"]
    assert film.credit is None and film.end == film.score_end == target["end"]
    for profile in shipping.PROFILES:
        shipping.verify_film(target, out, profile, profiles[profile["name"]])
    seal_film_fixture(out, plan, target, profiles)
    assert shipping.verify(plan, target["id"], out)["status"] == "offline-verified"


def test_resealed_film_alias_cannot_select_another_source_mask(tmp_path, codec_dxc):
    import nw20_composition as composition
    from test_ci_film_atlas_aliases import HEADER, ROW

    # A short independently authored A/B/A film needs aliases at QHD. Both
    # physical regions have the same shape but different pixels, so changing
    # the final A reference to B is format-valid and visibly source-wrong.
    out = tmp_path / "delivery"
    source = out / "source/fixtures/whole_film"
    shutil.copytree(ROOT / "fixtures/whole_film", source)
    path = source / "signal.nwgraph"
    document = compiler.load_graph(path)
    layers = [{"id": name, "extent": [16, 9], "center": [0, .5], "size": [1, 1],
               "mask": base64.b64encode(zlib.compress(bytes([value]) * (16 * 9))).decode("ascii")}
              for name, value in (("mask_a", 255), ("mask_b", 127))]
    (source / "aliases.json").write_bytes(shipping.encode({"layers": layers}))
    previous = "title_start"
    for index, layer in enumerate(("mask_a", "mask_b", "mask_a")):
        title = deepcopy(document.nodes["title_start"])
        title.node_id = "alias_" + str(index)
        title.operator_id = "nw.film.title"
        title.params = {"begin": [str(3000 * index)], "end": [str(3000 * (index + 1))],
                        "fade_in": ["0"], "fade_out": ["1"], "source": ["aliases.json"], "layer": [layer]}
        title.inputs = {"previous": (previous, "out")}
        document.nodes[title.node_id] = title
        previous = title.node_id
    document.nodes["compose"].inputs["titles"] = (previous, "out")
    path.write_text(compiler.emit_semantic_graph_text(document), encoding="utf-8")
    document = compiler.load_graph(path)
    film = composition.read(document)
    target = {"id": "fixture.aliases", "kind": "film", "graph": "fixtures/whole_film/signal.nwgraph"}
    profile = shipping.PROFILES[1]
    exported = tmp_path / "QHD-export"
    report = whole.export(document, exported, dxc="synthetic-codec-test", generic_assets=True,
                          render_profile=profile["render_profile"])
    raw = (exported / "film.nwp").read_bytes()
    evidence = {"role": shipping.FILM_ROLE, "extent": profile["extent"],
                "inbox_imports": [], "shared_build": "shared-film-build"}

    def install(payload, atlas):
        image = pe(payload)
        report.update(delivery_state="whole-film-executable", native_assets_verified=True,
                      package_bytes=len(payload), package_sha256=rs.sha(payload), title_sha256=rs.sha(atlas),
                      executable_bytes=len(image), executable_sha256=rs.sha(image))
        directory = out / profile["name"]
        directory.mkdir(exist_ok=True)
        for name, value in (("film.nwp", payload), ("nodewerk-player.exe", image), ("composition.json", shipping.encode(report))):
            (directory / name).write_bytes(value)

    model = nwp.decode_package(raw, allow_dev=False)
    atlas = next(p.value for p in model.parameters if p.type == "film_overlay_v1")
    offsets = [ROW.unpack_from(atlas, HEADER.size + ROW.size * i)[6] for i in range(3)]
    assert offsets[0] == offsets[2] != offsets[1]
    install(raw, atlas)
    shipping.verify_film(target, out, profile, evidence)

    tampered = bytearray(atlas)
    struct.pack_into("<I", tampered, HEADER.size + 2 * ROW.size + 24, offsets[1])
    changed_atlas = bytes(tampered)
    assert nwp._film_overlay_clock(changed_atlas) == (film.score_end, film.end, *profile["extent"])
    # Recompile the same source with the substituted buffer so the package's
    # compiler fingerprint also truthfully binds the forged atlas. No stale
    # checksum, report field, shader descriptor or PE can explain rejection.
    changed, *_ = whole.compile_whole(document, film, changed_atlas, dxc="synthetic-codec-test",
        cache_dir=None, optimization="O2", allow_unpinned_dxc=False, stage=tmp_path / "tamper",
        render_extent=tuple(profile["extent"]))
    admitted = nwp.decode_package(changed, allow_dev=False)
    assert admitted.shaders == model.shaders and admitted.frame == model.frame
    assert admitted.resources == model.resources and admitted.audio_song == model.audio_song
    install(changed, changed_atlas)
    with pytest.raises(ValueError, match="independent lowering"):
        shipping.verify_film(target, out, profile, evidence)


@pytest.mark.skipif(os.name != "nt", reason="pinned Windows whole-film linker and CPU-only package checker required")
def test_real_windows_bunt_three_profile_export_and_native_reader(tmp_path):
    """Real DXIL, three ordinary links and native reads; no graphics execution."""
    from ci import release_inputs, runner_budget
    from native_uhd_smoke import checker_output
    source = rs.git(ROOT, "rev-parse", "HEAD").decode().strip()
    authority = {"source": source}
    target = shipping.selected({"targets": shipping.catalog(ROOT, source)}, "sample.candytron-opening")
    shipping.verify_checkout_sources(ROOT, [target])
    root = shipping.owned_scratch_root(tmp_path)
    resolved_dxc = compiler.resolve_dxc(os.environ.get("NW08A_DXC_EXE"))
    assert resolved_dxc is not None, "pinned Windows DXC is required"
    dxc = Path(resolved_dxc).resolve(strict=True)
    hosted = os.environ.get("GITHUB_ACTIONS") == "true"
    slots = runner_budget.hosted_build_slots() if hosted else runner_budget.build_slots()
    # Focused dispatch provisions the pinned tools, not integration's
    # release-template artifact. Reuse an existing authenticated release
    # tree when supplied; otherwise configure one private CPU-checker root.
    # Do not build an unused procedural-image player or require WARP.
    owner = runner_budget.OwnedBuilds(480, 150, 300, 20) if hosted else None
    family = owner.family() if owner else None

    def setup(name, argv, phase, timeout):
        if owner:
            owner.call("focused-production/" + name, family, argv, cwd=ROOT,
                       env=runner_budget.child_environment(slots), phase=phase)
        else:
            subprocess.run(argv, cwd=ROOT, check=True, timeout=timeout,
                           env=runner_budget.child_environment(slots))

    template = os.environ.get("NW08A_PLAYER_TEMPLATE")
    if template:
        build = exporter._cmake_build_root_from_template(Path(template).resolve(strict=True))
    else:
        build = root / "release-checker"
        # The capability checker is not an approved isolated LTCG target.
        # Keep the ordinary one-slot linker policy and bounded Ninja build.
        setup("configure", ["cmake", "--preset", "nw07-release", "-B", str(build),
                           "-DNW_BUILD_AUDIO=OFF", "-DNW_ENFORCE_PINNED_TOOLCHAIN=ON",
                           "-DNW_DXC_EXECUTABLE=" + dxc.as_posix()], "configure", 150)
    facts = release_inputs.configuration(build)
    shipping.verify_build_facts(facts, authority, ROOT, native=True)
    entries = release_inputs.cache_entries(build)
    cmake = Path(entries["CMAKE_COMMAND"][1])
    assert cmake.is_absolute() and cmake.is_file() and cmake.name.lower() == "cmake.exe"
    # Build only the checker before temporary film assets are generated.
    setup("checker", [str(cmake), "--build", str(build), "--target", "nw06_capability_check",
                      "--parallel", str(slots)], "build", 300)
    assert facts == release_inputs.configuration(build)
    checker = build / "nw06_capability_check.exe"
    assert checker.is_file() and not checker.is_symlink()
    out, work = root / "delivery", root / "work"
    out.mkdir()
    work.mkdir()
    shipping.stage_sources(ROOT, target, out)
    profiles, film_facts = shipping.build_film(ROOT, authority, target, out, work, dxc)
    shipping.verify_build_facts(film_facts, authority, ROOT)
    for profile in shipping.PROFILES:
        package = out / profile["name"] / "film.nwp"
        model = nwp.decode_package(package.read_bytes(), allow_dev=False)
        checked = subprocess.run([str(checker), str(package)], cwd=ROOT, check=True,
                                 capture_output=True, text=True, timeout=30)
        assert checked.stdout == checker_output(model) and not checked.stderr
        shipping.verify_film(target, out, profile, profiles[profile["name"]])


def seal_film_fixture(out, plan, target, profiles):
    from ci import release_inputs
    for name in (shipping.RECEIPT, "SHA256.txt", "README.md"):
        (out / name).unlink(missing_ok=True)
    shipping.write_new(out, "README.md", shipping.guide(plan, target))
    files = shipping.inventory(out)
    shipping.write_new(out, "SHA256.txt", "".join(h + "  " + p + "\n" for p, h in files.items()).encode())
    tools = {key: "1" * 64 for key in ("CMAKE_TOOLCHAIN_FILE", "CMAKE_CXX_COMPILER", "CMAKE_LINKER",
                                      "NW_DXC_EXECUTABLE", "CMAKE_MAKE_PROGRAM")}
    tools["CMAKE_TOOLCHAIN_FILE"] = rs.sha(rs.git(ROOT, "show", plan["source"] + ":cmake/toolchains/msvc-x64.cmake"))
    receipt = {"version": 1, "role": shipping.ROLE, "state": "unqualified-build-input", "scope": shipping.SCOPE,
        "plan": plan["id"], **{k: plan[k] for k in ("source", "tree", "repository", "run", "attempt")},
        "target": target, "toolchain": plan["toolchain"], "profiles": profiles,
        "build_facts": {"effective": {**release_inputs.EXPECTED, "NW_BUILD_AUDIO": "ON"}, "tools": tools},
        "files": shipping.inventory(out)}
    shipping.write_new(out, shipping.RECEIPT, shipping.encode(receipt))
    return receipt


def test_full_receipt_verification_rejects_missing_resealed_and_foreign_members(tmp_path, codec_dxc, plan, monkeypatch):
    target, out, profiles = film_fixture(tmp_path, codec_dxc, plan)
    plan = {**plan, "targets": [target]}
    # This short codec film is deliberately not a public catalog entry. Exact
    # production-plan authority is exercised separately against the real tree.
    monkeypatch.setattr(shipping, "validate_plan", lambda received, repo: shipping.need(received == plan, "wrong test plan"))
    seal_film_fixture(out, plan, target, profiles)
    assert shipping.verify(plan, target["id"], out)["status"] == "offline-verified"

    # Test the actual parent admission/aggregation path without substituting
    # production codec doubles into a fresh interpreter.
    def profile_batch(repo, candidate, item, root, scratch, receipt_sha):
        assert candidate == plan and item == target and root == out
        assert shipping.members.sha(root / shipping.RECEIPT) == receipt_sha
        receipt = shipping.object_json((root / shipping.RECEIPT).read_bytes())
        proofs = []
        for profile in shipping.PROFILES:
            work = scratch / profile["name"]
            work.mkdir()
            proofs.append(shipping._profile_replay(repo, candidate, item, root,
                          profile, receipt["profiles"][profile["name"]], work))
        return proofs
    monkeypatch.setattr(shipping, "_parallel_profile_replays", profile_batch)
    assert shipping.verify(plan, target["id"], out, parallel=True) == shipping.verify(plan, target["id"], out)
    pristine = tmp_path / "pristine"
    shutil.copytree(out, pristine)
    cases = (
        lambda: (out / "QHD/film.nwp").unlink(),
        lambda: (out / "UHD/nodewerk-player.exe").write_bytes(b"not a PE"),
        lambda: (out / "source/fixtures/whole_film/signal.song.json").write_bytes(b"{}"),
        lambda: (out / "extra.exe").write_bytes(b"unplanned"),
    )
    for mutate in cases:
        shutil.rmtree(out)
        shutil.copytree(pristine, out)
        mutate()
        # Resealing checksums cannot substitute for authored-source, complete
        # profile and package/PE verification.
        seal_film_fixture(out, plan, target, profiles)
        with pytest.raises(ValueError):
            shipping.verify(plan, target["id"], out)
        with pytest.raises(ValueError):
            shipping.verify(plan, target["id"], out, parallel=True)
    shutil.rmtree(out)
    shutil.copytree(pristine, out)
    receipt = shipping.object_json((out / shipping.RECEIPT).read_bytes())
    receipt["attempt"] = "1"
    (out / shipping.RECEIPT).write_bytes(shipping.encode(receipt))
    with pytest.raises(ValueError, match="run/attempt"):
        shipping.verify(plan, target["id"], out)


def test_linux_production_verifier_budget_and_shared_archive(tmp_path, monkeypatch):
    from ci import runner_budget
    import solid_surface_shader_verify as replay
    gib = 1024**3
    assert runner_budget.production_verifier_workers(4, 14*gib, 3) == 2
    assert runner_budget.production_verifier_workers(2, 30*gib, 3) == 2
    assert runner_budget.production_verifier_workers(8, 0, 3) == 1
    assert runner_budget.production_verifier_workers(8, 30*gib, 3) == 3
    reads = {"/proc/meminfo": "MemAvailable: 14680064 kB\n",
             "/proc/self/cgroup": "0::/runner\n",
             "/proc/self/mountinfo": "1 0 0:1 / /sys/fs/cgroup rw - cgroup2 cgroup rw\n",
             "/sys/fs/cgroup/runner/memory.max": str(8*gib),
             "/sys/fs/cgroup/runner/memory.current": str(2*gib),
             "/sys/fs/cgroup/memory.max": "max"}
    def read(path):
        if str(path) not in reads:
            raise FileNotFoundError(path)
        return reads[str(path)]
    assert runner_budget.linux_available_memory(read=read) == 6*gib
    assert runner_budget.production_verifier_workers(4, 6*gib, 3) == 1
    if sys.platform != "linux":
        return
    archive = tmp_path / "official.tar.gz"
    data = b"pinned official archive test double"
    monkeypatch.setattr(replay, "ARCHIVE_SIZE", len(data))
    monkeypatch.setattr(replay, "ARCHIVE_SHA256", replay.sha(data))
    original = replay._official_archive_bytes
    downloads = []
    def acquire(path=None):
        if path is None:
            downloads.append(1)
            return data
        return original(path)
    monkeypatch.setattr(replay, "_official_archive_bytes", acquire)
    assert replay._shared_archive_bytes(archive) == data
    assert replay._shared_archive_bytes(archive) == data
    assert downloads == [1]
    archive.chmod(0o600)
    archive.write_bytes(b"tampered")
    with pytest.raises(ValueError, match="archive size/digest"):
        replay._shared_archive_bytes(archive)


@pytest.mark.parametrize("name", ["../escape", "/absolute", "x/../escape", "x\\escape", "C:escape", "aux.exe"])
def test_package_paths_reject_escapes(tmp_path, name):
    with pytest.raises(ValueError):
        shipping.write_new(tmp_path, name, b"no")
    assert not (tmp_path.parent / "escape").exists()


def test_inventory_rejects_links_and_case_aliases(tmp_path):
    outside = tmp_path / "outside"
    outside.write_bytes(b"not delivered")
    root = tmp_path / "delivery"
    root.mkdir()
    (root / "linked").symlink_to(outside)
    with pytest.raises(ValueError, match="linked"):
        shipping.inventory(root)
    (root / "linked").unlink()
    (root / "README.md").write_bytes(b"one")
    (root / "readme.md").write_bytes(b"two")
    with pytest.raises(ValueError, match="case-aliased"):
        shipping.inventory(root)


def test_json_and_unknown_target_fail_closed(plan):
    for raw in (b'{"role":1,"role":2}', b'{"value":NaN}', b'[]'):
        with pytest.raises(ValueError):
            shipping.object_json(raw)
    with pytest.raises(ValueError, match="unknown"):
        shipping.selected(plan, "fixture_only")


def test_film_build_reuses_one_root_serially(tmp_path, monkeypatch, plan):
    from ci import release_inputs
    target = next(t for t in plan["targets"] if t["kind"] == "film")
    out, work = tmp_path / "out", tmp_path / "work"
    out.mkdir(); work.mkdir()
    shipping.stage_sources(ROOT, target, out)
    monkeypatch.setattr(shipping, "read_film", lambda *_: None)
    monkeypatch.setattr(shipping, "pe_imports", lambda *_: ["kernel32.dll"])
    monkeypatch.setattr(release_inputs, "configuration", lambda *_: {"test": "same-config"})
    calls = []
    real_run = shipping.subprocess.run

    def run(command, **kwargs):
        if len(command) < 5 or command[2] != "export":
            return real_run(command, **kwargs)
        calls.append(command)
        player = Path(command[4])
        player.write_bytes(b"codec-only-placeholder")
        export = player.with_suffix(".export")
        export.mkdir()
        (export / "film.nwp").write_bytes(b"codec-only-placeholder")
        (export / "composition.json").write_text("{}")
    monkeypatch.setattr(shipping.subprocess, "run", run)
    profiles, facts = shipping.build_film(ROOT, plan, target, out, work, tmp_path / "dxc.exe")
    assert len(calls) == 3 and list(profiles) == ["FHD", "QHD", "UHD"]
    assert [c[c.index("--render-profile") + 1] for c in calls] == ["1080p", "1440p", "2160p"]
    assert {c[c.index("--film-build-dir") + 1] for c in calls} == {str(work / "shared-film-build")}
    assert all(c[2] == "export" and c[3] == str(shipping.film_source(target, out)) for c in calls)

    # Exercise the hosted orchestration using the ordinary owned scheduler
    # interface. The portable test observes dependencies and failure promotion;
    # Windows CI supplies the actual subprocess retirement and overlap evidence.
    from ci import runner_budget
    monkeypatch.setattr(runner_budget, "hosted_build_slots", lambda: 4)
    stages, batches = [], []

    class Owner:
        domain = object()

        def family(self):
            return self.domain

        def call(self, name, family, command, *, cwd, env, phase):
            assert family is self.domain and phase == "build"
            assert env["NW_CI_CPU_SLOTS"] == env["CMAKE_BUILD_PARALLEL_LEVEL"]
            request = Path(command[-1])
            stage = command[command.index("--stage") + 1]
            local = request.parent
            stages.append((stage, local.name))
            if stage == "helper":
                (local / "nw_graph_cli.exe").write_bytes(b"test-helper")
                return
            assert env["NW_CI_SHARED_DIGEST_SOURCE"] == plan["source"]
            assert env["NW_CI_SHARED_DIGEST_SHA256"] == rs.sha(b"test-helper")
            if stage == "prepare":
                (local / "prepared").mkdir()
            else:
                assert (local / "prepared").is_dir()
                player = local / "nodewerk-player.exe"
                run([sys.executable, "nodewerkc.py", "export", "source", str(player)])
                (local / "link-facts.json").write_text(json.dumps(facts))

    def schedule(tasks, *, owner, max_workers, total):
        assert max_workers == 2 and total == 4
        batches.append([name for name, _, _ in tasks])
        for _, _, action in tasks:
            action(4 // len(tasks), owner.family())

        class Result:
            def require_success(self):
                return []

        return Result()

    monkeypatch.setattr(runner_budget, "run_independent_owned", schedule)
    owned_out, owned_work = tmp_path / "owned-out", tmp_path / "owned-work"
    owned_out.mkdir(); owned_work.mkdir()
    shipping.stage_sources(ROOT, target, owned_out)
    owned_profiles, owned_facts = shipping.build_film(
        ROOT, plan, target, owned_out, owned_work, tmp_path / "dxc.exe", owner=Owner())
    assert owned_facts == facts and owned_profiles == profiles
    assert stages == [("helper", "film-helper"), ("prepare", "FHD"), ("link", "FHD"),
                      ("prepare", "QHD"), ("link", "QHD"), ("prepare", "UHD"), ("link", "UHD")]
    assert batches == [["production/film-FHD/prepare"],
                       ["production/film-FHD/link", "production/film-QHD/prepare"],
                       ["production/film-QHD/link", "production/film-UHD/prepare"],
                       ["production/film-UHD/link"]]

    # Post-link facts are checked for each actual profile, not just for
    # inter-profile consistency after the mutable shared tree is reused.
    link_tools={"CMAKE_LINKER":"1"*64}
    for selected_profile in ("FHD","QHD","UHD",None):
        class ProfileTools(Owner):
            def call(self,name,family,command,**kw):
                super().call(name,family,command,**kw)
                if name.endswith("/link"):
                    local=Path(command[-1]).parent
                    (local/"link-facts.json").write_text(json.dumps({"tools":link_tools}))
                    (local/"link-cmake.sha256").write_text(("3" if local.name==selected_profile else "2")*64)
        suffix=selected_profile or "all-match"
        w,o=tmp_path/("tool-work-"+suffix),tmp_path/("tool-out-"+suffix)
        w.mkdir(); o.mkdir()
        shipping.stage_sources(ROOT,target,o)
        args=(ROOT,plan,target,o,w,tmp_path/"dxc.exe")
        kw={"owner":ProfileTools(),"expected_tools":{**link_tools,"CMAKE_COMMAND":"2"*64}}
        if selected_profile:
            with pytest.raises(ValueError,match="actual film link tools"):
                shipping.build_film(*args,**kw)
            assert not (o/shipping.RECEIPT).exists()
        else:
            assert len(shipping.build_film(*args,**kw)[0])==3

    failed_out, failed_work = tmp_path / "failed-out", tmp_path / "failed-work"
    failed_out.mkdir(); failed_work.mkdir()
    shipping.stage_sources(ROOT, target, failed_out)
    stages.clear()
    batches.clear()

    class FailingOwner(Owner):
        def call(self, name, family, command, **kwargs):
            if name == "production/film-QHD/prepare":
                raise RuntimeError("causal profile failure")
            super().call(name, family, command, **kwargs)

    with pytest.raises(RuntimeError, match="causal profile failure"):
        shipping.build_film(ROOT, plan, target, failed_out, failed_work,
                            tmp_path / "dxc.exe", owner=FailingOwner())
    assert stages == [("helper", "film-helper"), ("prepare", "FHD"), ("link", "FHD")]
    assert not any((failed_out / p["name"]).exists() for p in shipping.PROFILES)
    assert not (failed_out / shipping.RECEIPT).exists()


@pytest.mark.parametrize("authored", [False, True], ids=["neutral", "debris-master"])
def test_recipe_release_rejects_resealed_source_bytes_and_wrong_fingerprint(tmp_path, codec_dxc, monkeypatch, authored):
    import nw06_retained_geometry_recipe as recipe

    if authored:
        sampled_codec(monkeypatch)
    graph_path = ("samples/debris-village-study/debris-village-study.nwgraph" if authored
                  else "fixtures/nw06/retained-clothing/mixed-return-fhd.nwgraph")
    target = {"id": "fixture.retained-recipes", "kind": "film", "graph": graph_path}
    out = tmp_path / "delivery"
    parent = Path(graph_path).parent
    source = out / "source" / parent
    shutil.copytree(ROOT / parent, source)
    if not authored:
        child = source / "dual-receiver-fhd.nwgraph"
        child.write_text(child.read_text(encoding="utf-8").replace(
            "nw.render.retained_passes@2.0.0", "nw.render.retained_passes@8.0.0", 1), encoding="utf-8")
    document, film = shipping.read_film(target, out)
    profile = shipping.PROFILES[0]
    exported = tmp_path / "exported"
    report = whole.export(document, exported, dxc="synthetic-codec-test", generic_assets=True,
                          render_profile=profile["render_profile"])
    raw = (exported / "film.nwp").read_bytes()
    model = nwp.decode_package(raw, allow_dev=False)
    directory = out / profile["name"]
    directory.mkdir()
    evidence = {"role": shipping.FILM_ROLE, "extent": profile["extent"],
                "inbox_imports": [], "shared_build": "shared-film-build"}

    def install(payload):
        image = pe(payload)
        report.update(delivery_state="whole-film-executable", native_assets_verified=True,
                      package_bytes=len(payload), package_sha256=rs.sha(payload),
                      executable_bytes=len(image), executable_sha256=rs.sha(image))
        for name, value in (("film.nwp", payload), ("nodewerk-player.exe", image), ("composition.json", shipping.encode(report))):
            (directory / name).write_bytes(value)

    install(raw)
    shipping.verify_film(target, out, profile, evidence)
    extent = tuple(profile["extent"])
    atlas = whole.overlay_atlas(film, extent)
    resources, params, init, frame, roots, shaders, maximum = whole.lower_program(document, film, atlas, extent)
    producer = next(p for p in params if p.type == recipe.TYPE and struct.unpack_from("<I", p.value, 8) == (recipe.PRODUCER,))
    edited = bytearray(producer.value)
    assembly = struct.unpack_from("<I", edited, 32+8*12)[0]
    struct.pack_into("<f", edited, assembly+56, 1.125)
    changed_params = [replace(p, value=bytes(edited)) if p == producer else p for p in params]
    stage = tmp_path / "edited"
    stage.mkdir()
    # The ordinary writer recomputes CAP, profile and container integrity for
    # the internally consistent changed recipe and retains the same kernel.
    with monkeypatch.context() as draft:
        draft.setattr(whole, "lower_program", lambda *_args, **_kw: (resources, changed_params, init, frame, roots, shaders, maximum))
        altered, *_ = whole.compile_whole(document, film, atlas, dxc="synthetic-codec-test", cache_dir=None,
            optimization="O2", allow_unpinned_dxc=False, stage=stage, render_extent=extent)
    parsed = nwp.decode_package(altered, allow_dev=False)
    assert parsed.shaders == model.shaders and parsed.initialization == model.initialization
    assert parsed.capability.compiler_fingerprint != model.capability.compiler_fingerprint
    install(altered)
    with pytest.raises(ValueError, match="independent lowering"):
        shipping.verify_film(target, out, profile, evidence)

    cap = replace(model.capability, compiler_fingerprint="sha256:v1:" + "1"*64)
    cap = replace(cap, profile_fingerprint=cap.computed_profile_fingerprint())
    install(nwp.encode_package(replace(model, capability=cap)))
    with pytest.raises(ValueError, match="shader-source fingerprint"):
        shipping.verify_film(target, out, profile, evidence)


def test_production_retirement_never_displaces_newer_active_or_queued_runs(tmp_path):
    workflow = (ROOT / ".github/workflows/production.yml").read_text(encoding="utf-8")
    assert "group: nodewerk-production-main-${{ github.sha }}" in workflow
    assert "group: nodewerk-production-${{ github.sha }}-${{ matrix.artifact_key }}" in workflow
    assert "fail-fast: false" in workflow
    assert workflow.index("id: authorize") < workflow.index("name: Retire only older")
    script = workflow.split("name: Retire only older admitted production pushes", 1)[1].split(
        "script: |\n", 1)[1].split("\n    - uses: actions/checkout", 1)[0]
    import textwrap
    # Exercise the actual workflow code with mock API results; no network or publication.
    harness = """
const assert = require('node:assert/strict');
const run = (id, number, sha, status) => ({
  id, run_number:number, head_sha:sha, status, workflow_id:7, event:'push', head_branch:'main'
});
const a=run(10,1,'a','in_progress'), b=run(20,2,'b','in_progress'),
      queued=run(30,3,'c','queued'), same=run(40,1,'b','queued');
async function exercise(current, main, expected, rejects=false) {
  const cancelled=[];
  const context={repo:{owner:'example',repo:'repo'},runId:current.id,sha:current.head_sha};
  const github={rest:{actions:{
    getWorkflowRun:async()=>({data:current}),
    listWorkflowRuns:()=>{},
    cancelWorkflowRun:async({run_id})=>cancelled.push(run_id)
  },repos:{getCommit:async()=>({data:{sha:main}})}},
    paginate:async()=>[a,b,queued,same]};
  const core={info:()=>{}};
  const execute=async()=>{ SCRIPT };
  if(rejects) await assert.rejects(execute,/Main moved/); else await execute();
  assert.deepEqual(cancelled,expected);
}
(async()=>{
  await exercise(a,'b',[],true);  // older rerun cannot affect B or C
  await exercise(b,'b',[10]);     // new B retires A, not queued C or same-source
  await exercise(queued,'c',[10,20,40]); // genuinely superseding push
})().catch(error=>{console.error(error);process.exitCode=1;});
"""
    js = tmp_path / "retirement.cjs"
    js.write_text(harness.replace("SCRIPT", textwrap.dedent(script)), encoding="utf-8")
    result = subprocess.run(["node", str(js)], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr


def test_linux_owned_production_failed_peer_retires_group_and_queued_profile(tmp_path):
    if sys.platform != "linux":
        pytest.skip("actual Linux process group contract")
    import time
    from ci.linux_owned import Command, LinuxOwner
    ready = tmp_path / "ready"
    queued = tmp_path / "queued"
    descendant = "import time; time.sleep(60)"
    stalled = ("import pathlib,subprocess,sys,time; "
               "p=subprocess.Popen([sys.executable,'-c',sys.argv[2]]); "
               "pathlib.Path(sys.argv[1]).write_text(str(p.pid)); time.sleep(60)")
    failed = ("import pathlib,sys,time; p=pathlib.Path(sys.argv[1]); "
              "exec('while not p.exists():\\n time.sleep(.01)'); sys.exit(7)")
    def command(name, code, *args):
        return Command(name, [sys.executable, "-c", code, *map(str, args)], tmp_path, dict(os.environ), 5)
    started = time.monotonic()
    promoted = tmp_path / "published"
    with pytest.raises(RuntimeError, match="failed: command exited 7"):
        LinuxOwner(8, 2).run([
            command("stalled", stalled, ready, descendant),
            command("failed", failed, ready),
            command("queued", "import pathlib,sys; pathlib.Path(sys.argv[1]).touch()", queued)
        ], workers=2)
        promoted.touch()
    assert time.monotonic() - started < 8
    assert not queued.exists() and not promoted.exists()
    assert ready.exists()
    with pytest.raises(ProcessLookupError):
        os.kill(int(ready.read_text()), 0)


def test_linux_sampled_budget_charges_concurrent_active_replay(tmp_path, monkeypatch):
    from retained_sampling_shader_verify import sampled_usage, check_sampled_usage, _record_sampling
    import retained_sampling_shader_verify as replay
    a, b = tmp_path / "FHD.json", tmp_path / "QHD.json"
    _record_sampling(a, 100, 450)
    _record_sampling(b, 350, None)
    monkeypatch.setattr(replay.time, "monotonic", lambda: 850)
    assert sampled_usage([a, b]) == (850, True)
    assert check_sampled_usage([a, b]) == 50
    monkeypatch.setattr(replay.time, "monotonic", lambda: 900)
    with pytest.raises(ValueError, match="three-profile verification budget exceeded"):
        check_sampled_usage([a, b])
    _record_sampling(b, 350, 900)
    assert check_sampled_usage([a, b]) == 0
    with pytest.raises(ValueError, match="three-profile verification budget exceeded"):
        shipping._collect_profile_replay({}, {"name": "QHD"},
            {"extent":[2560,1440],"source":"fixture","records":[],"metrics":{},"seconds":551}, 550)


def test_linux_owned_production_shared_replay_exhaustion_cancels_active_groups(tmp_path):
    if sys.platform != "linux":
        pytest.skip("actual Linux process group contract")
    import time
    from ci.linux_owned import Command, LinuxOwner
    from retained_sampling_shader_verify import check_sampled_usage
    accounts = [tmp_path / (name + ".json") for name in ("FHD", "QHD")]
    marker = tmp_path / "queued"
    published = tmp_path / "published"
    writer = ("import json,pathlib,sys,time; p=pathlib.Path(sys.argv[1]); "
              "tmp=p.with_suffix('.pending'); "
              "tmp.write_text(json.dumps({'start':time.monotonic(),'end':None})); "
              "tmp.replace(p); time.sleep(60)")
    def command(name, code, path):
        return Command(name, [sys.executable, "-c", code, str(path)], tmp_path, dict(os.environ), 5)
    started = time.monotonic()
    with pytest.raises(ValueError, match="three-profile verification budget exceeded"):
        LinuxOwner(8, 2).run([
            command("FHD", writer, accounts[0]), command("QHD", writer, accounts[1]),
            command("UHD", "import pathlib,sys; pathlib.Path(sys.argv[1]).touch()", marker)
        ], workers=2, check=lambda: check_sampled_usage(accounts, allowance=0.5))
        published.touch()
    assert time.monotonic() - started < 8
    assert all(path.exists() for path in accounts)
    assert not marker.exists() and not published.exists()

@pytest.mark.skipif(sys.platform != "win32", reason="pinned ordinary Windows exporter and CPU checker required")
def test_real_windows_rpt5_standalone_subdivision_transport():
    from raster_subdivision_verify import SELECTOR, run_focused
    if json.loads(os.environ.get("FOCUSED_TESTS_JSON","[]")) != [SELECTOR]:
        pytest.skip("explicit exact standalone evidence selector only")
    run_focused()

def test_rpt5_sealed_subdivision_replay_is_complete_and_normalizes_combined_roles():
    from raster_subdivision_verify import ROLE, verify_programs
    from nwp_raster_grouped import STENCIL_ENTRY
    from test_nw06_raster_generated_groups import SOURCE, structural_model
    import nw06_raster as raster
    import nwp_raster_grouped as wire

    document = compiler.load_graph(SOURCE)
    document.nodes["carrier_surface"].params["iterations"] = ["3"]
    document.nodes["carrier_box"].params["tessellation"] = ["1", "2", "2"]
    leaf = raster.lower_program(document,(96,96))
    model = structural_model(document)
    current = [s for s in model.shaders if s.entry_point == STENCIL_ENTRY]
    model = replace(model, capability=replace(model.capability, toolchain_dxc_version="1.8.2407.7",
                                              toolchain_identity="dxc:1.8.2407.7"))
    good, donor = b"fixture expected actual blob", b"fixture substituted valid role metadata"
    assert len(current) == 2
    for s in current:
        model = replace(model, shaders=[replace(row,blob=good) if row.shader_id == s.shader_id else row for row in model.shaders])

    class Replay:
        def __init__(self):
            self.calls = []
        def verify(self, *, hlsl, slot, actual_dxil, stencil_count, **_):
            assert hlsl and stencil_count == 1026
            self.calls.append(slot)
            if actual_dxil != good:
                raise ValueError("actual substituted bytes")
            return dict(windows_dxil_sha256=rs.sha(actual_dxil), linux_dxil_sha256=rs.sha(good),
                        canonical_ir_sha256=rs.sha(hlsl.encode()))

    params = dict(resources=leaf.resources,parameters=leaf.parameters,roots=leaf.roots,
                  initialization=leaf.initialization,shaders={s.shader_id:s.generated for s in leaf.shaders},
                  mode="linked",extent=(96,96),binding={"input": "fixture only"})
    replay = Replay()
    receipt = verify_programs(model,replay=replay,**params)
    assert receipt["matched_slots"] == 2 and receipt["distinct_compiles"] == 1
    assert replay.calls == [s.shader_id for s in current]
    mixed = {ROLE:receipt,shipping.POINT_SHADOW_PROGRAMS:{"primary_comparisons":3},
        shipping.QUAD_FRACTURE_PROGRAMS:{"verified":True},shipping.RETAINED_SAMPLING_PROGRAMS:{"seconds":1.0}}
    with pytest.raises(ValueError,match="invalid typed peer replay"):
        shipping.program_replay_roles({"format":"nodewerk.linked-program-replays","version":1,"roles":mixed})
    mixed = {ROLE:receipt,shipping.POINT_SHADOW_PROGRAMS:{
        "format":"nodewerk.point-shadow-program-replay","version":1,"source_digest":"sha256:v1:"+"f"*64,
        "extent":[96,96],"programs":[dict(slot=1,entry="FilmCompose",binding=None,expected_program=0,
               **{name:"a"*64 for name in ("hlsl_sha256","windows_dxil_sha256","linux_dxil_sha256","canonical_ir_sha256")})],
        "metrics":dict(distinct_compiles=1,matched_slots=1,wall_seconds_since_first_replay=0.1,peak_single_tool_rss_kib=1),
        "primary_comparisons":0,"primary_compiles":0}}
    assert shipping.program_replay_roles({"format":"nodewerk.linked-program-replays","version":1,"roles":mixed}) == mixed
    with pytest.raises(ValueError,match="unversioned"):
        shipping.program_replay_roles(mixed)
    roles = dict(mixed)
    roles.pop(ROLE)
    with pytest.raises(ValueError,match="unknown typed"):
        shipping.program_replay_roles({"format":"nodewerk.linked-program-replays","version":1,"roles":roles})
    replay.calls.clear()
    substituted = replace(model, shaders=[replace(row,blob=donor) if row.shader_id == current[-1].shader_id
                                          else row for row in model.shaders])
    with pytest.raises(ValueError,match="actual substituted"):
        verify_programs(substituted,replay=replay,**params)
    assert replay.calls == [s.shader_id for s in current]

    param = next(row for row in model.parameters if row.type == wire.STENCIL_TYPE)
    raw = bytearray(param.value)
    change_at = 4*(1026+1)+4
    struct.pack_into("<I",raw,change_at,0x3e000000)
    modified = replace(model,parameters=[replace(row,value=bytes(raw)) if row==param else row for row in model.parameters])
    with pytest.raises(ValueError,match="source table bytes differ"):
        verify_programs(modified,replay=Replay(),**params)

def test_rpt5_typed_parent_join_rejects_missing_peer_role_or_valid_slot():
    from types import SimpleNamespace
    from raster_subdivision_verify import ROLE
    digest = "sha256:v1:"+"f"*64
    blob = b"sealed actual program"
    hashes = dict(hlsl_sha256="b"*64,windows_dxil_sha256=rs.sha(blob),
                  linux_dxil_sha256="c"*64,canonical_ir_sha256="d"*64)
    role = shipping.QUAD_FRACTURE_PROGRAMS
    binding = dict(cue=0,begin=0,end=10,local_start=0,scene_resource=16,
                   child_digest="e"*64,root="shader",recipe_sha256="f"*64)
    rows = [dict(slot=i,entry=entry,binding=binding,**hashes) for i,entry in
            enumerate(("CSMain","FilmRefit"),1)]
    metrics = dict(distinct_compiles=2,matched_slots=2,wall_seconds_since_first_replay=0.1,peak_single_tool_rss_kib=1)
    peer = dict(format="nodewerk.quad-fracture-program-replay",version=1,extent=[96,96],source_digest=digest,
                programs=rows,metrics=metrics)
    model = SimpleNamespace(shaders=[SimpleNamespace(entry_point=row["entry"],blob=blob) for row in rows])
    sources = [SimpleNamespace(hlsl_sha256="b"*64)] * len(rows)
    def join(roles,demanded):
        shipping._match_typed_peer_slots(roles,model,(96,96),demanded=demanded,source_digest=digest,
                                         source_shaders=sources)
    demand = {role:{(row["slot"],row["entry"]) for row in rows}}
    join({ROLE:object(),role:peer},demand)
    with pytest.raises(ValueError,match="roles differ"):
        join({ROLE:object()},demand)
    with pytest.raises(ValueError,match="slot roster"):
        join({ROLE:object(),role:{**peer,"programs":rows[:1],"metrics":dict(metrics,distinct_compiles=1,matched_slots=1)}},demand)


def test_parallel_production_demand_is_retired_before_replay_with_same_owner(tmp_path,monkeypatch):
    import os
    from ci import linux_owned
    from ci import runner_budget

    if sys.platform != "linux":
        return
    scratch = tmp_path / "owned"
    scratch.mkdir()
    shipping_root = tmp_path / "release"
    shipping_root.mkdir()
    helper_src = tmp_path / "helper.cpp"
    helper_src.write_text("int main() { return 0; }")
    monkeypatch.setattr(compiler,"_nw02_digest_sources",lambda:[helper_src])
    monkeypatch.setattr(runner_budget,"build_slots",lambda:5)
    monkeypatch.setattr(runner_budget,"linux_available_memory",lambda:14<<30)
    monkeypatch.setenv("GITHUB_ACTIONS","true")
    monkeypatch.setenv("PRODUCTION_INPUT_ARTIFACT_ID","12")
    monkeypatch.setenv("PRODUCTION_INPUT_ARCHIVE_SHA256","3"*64)
    monkeypatch.setenv("PYTHONPATH",str(ROOT / "tools/ci"))
    def forbidden(*args,**kwargs):
        pytest.fail("the parent finish callback tried to run a helper or lower the source")
    monkeypatch.setattr(compiler,"_verified_nw02_executable",forbidden)
    monkeypatch.setattr(shipping,"_profile_stencil_demand",forbidden)
    constructors = []
    actual_owner = linux_owned.LinuxOwner
    def make_owner(*args,**kwargs):
        assert args == (1050,20) and not kwargs
        owner = actual_owner(8,.8)
        constructors.append(owner)
        return owner
    monkeypatch.setattr(linux_owned,"LinuxOwner",make_owner)
    actual_popen = subprocess.Popen
    code = """
import os, sys
from pathlib import Path
import production_distribution as p
request=Path(sys.argv[1])
folder=request.parent
raw=request.read_bytes()
row=p.object_json(raw)
assert os.getpid()==os.getpgrp()
assert p.producer_archive()==row["artifact"]
profile=next(pf for pf in p.PROFILES if pf["name"]==row["profile"])
if sys.argv[2]=="prepare-profile-demand":
    authority=p._profile_authority(row["plan"],{"id":row["target"]},profile,row["receipt"])
    p.seal_profile_stencil_demand(folder,raw,dict(authority=authority,extent=profile["extent"],demand=None))
else:
    assert all((folder.parent / a["name"] / p.DEMAND_RECORD).is_file() for a in p.PROFILES)
    plan=row["plan"]
    p.write_new(folder,"result.json",p.encode(dict(profile=row["profile"],plan=plan["id"],
         source=plan["source"],run=plan["run"],attempt=plan["attempt"],receipt=row["receipt"],proof=None)))
"""
    def process(argv,**kwargs):
        if len(argv)==6 and argv[3] in ("prepare-profile-demand","verify-profile"):
            argv=[sys.executable,"-c",code,argv[5],argv[3]]
        return actual_popen(argv,**kwargs)
    monkeypatch.setattr(subprocess,"Popen",process)
    plan = {"id":"a"*64,"source":"b"*40,"tree":"c"*40,"run":"29","attempt":"1","repository":"Bateriusz/nodewerk"}
    assert shipping._parallel_profile_replays(ROOT,plan,{"id":"sample.candytron","kind":"sample"},
             shipping_root,scratch,"d"*64) == [None,None,None]
    assert len(constructors) == 1


def _check_film_local_campaign_ordered_peer_bindings(monkeypatch):
    """Source stand-ins are neutral; the real projectors and retired join run."""
    from copy import deepcopy
    from time import monotonic
    from types import SimpleNamespace
    import film_point_shadow_casters as casters
    import film_quad_fracture as fracture
    import point_shadow_shader_verify as point
    import quad_fracture_shader_verify as quad
    import retained_sampling_shader_verify as sampled

    source = "sha256:v1:"+"f"*64
    PEER = (shipping.POINT_SHADOW_PROGRAMS, shipping.QUAD_FRACTURE_PROGRAMS,
            shipping.RETAINED_SAMPLING_PROGRAMS)
    profile = shipping.PROFILES[0]
    extent = profile["extent"]
    authority = {"target":"sample.neutral","profile":"FHD"}
    digest = lambda n: format(n,"064x")
    point_feature = SimpleNamespace(name=casters.KEY,marker=casters.MARKER,version=1,binding_digest=digest(100))
    quad_feature = SimpleNamespace(name=fracture.KEY,version=1,binding_digest=digest(200))

    def authored(cue,feature):
        return SimpleNamespace(begin=cue*10,end=(cue+1)*10,local_start=2,
                               child_digest=digest(300+cue),root=f"scene_{cue}",features=[feature])

    labels = ["FilmPrepare","FilmRefit","CSMain","FilmCompose","CSMain","RetainedSampleCS","RetainedSampleCS"]
    codes = [SimpleNamespace(hlsl_sha256=digest(min(i,6)),entry_point=entry,target="cs_6_0",
                           family="neutral-film",thread_group=(8,8,1)) for i,entry in enumerate(labels,1)]
    shaders = [SimpleNamespace(shader_id=i,root_signature_id=100+i,entry_point=code.entry_point,target=code.target,
                family=code.family,thread_group_x=8,thread_group_y=8,thread_group_z=1,
                blob=f"neutral slot {i}".encode()) for i,code in enumerate(codes,1)]
    point_demand = [SimpleNamespace(slot=i,cue=1,entry=labels[i-1],authored=authored(1,point_feature))
                    for i in (3,1)]
    quad_demand = [SimpleNamespace(slot=i,cue=2,entry=labels[i-1],authored=authored(2,quad_feature))
                   for i in (5,2)]
    occurrences = [[0,digest(400)],[4,digest(400)]]
    selected = [(75,occurrences,8,codes[6],shaders[6]),(76,[[3,digest(500)]],9,codes[5],shaders[5])]
    film = SimpleNamespace(digest=source)
    doc = object()
    lowered = (None,None,None,(),None,codes)
    model = SimpleNamespace(shaders=shaders)
    inputs = (doc,film,model,lowered,tuple(extent))
    calls = []

    def owned_source(name,expected,result):
        def read(*actual):
            assert actual == expected
            calls.append(name)
            return result
        return read

    def cue_binding(cue,tag,value):
        return dict(cue=cue,begin=cue*10,end=(cue+1)*10,local_start=2,scene_resource=16+cue,
                    child_digest=digest(300+cue),root=f"scene_{cue}",**{tag:digest(value)})

    def common_row(i,binding,**extra):
        return dict(slot=i, entry=labels[i-1],binding=binding,hlsl_sha256=digest(min(i,6)),
                    windows_dxil_sha256=rs.sha(f"neutral slot {i}".encode()),**extra)

    def sample_row(i,owner,local,visits):
        return dict(slot=i,local_slot=local,root=100+i,table=owner,occurrences=visits,expected_program=0,
                    entry="RetainedSampleCS",family="neutral-film",target="cs_6_0",group=[8,8,1],
                    hlsl_sha256=digest(6),windows_dxil_sha256=rs.sha(f"neutral slot {i}".encode()))

    light = cue_binding(1,"policy_digest",100)
    split = cue_binding(2,"recipe_sha256",200)
    expected = {PEER[0]: [common_row(3,light,expected_program=0),common_row(1,light,expected_program=1),
                          common_row(4,None,expected_program=2)],
                PEER[1]: [common_row(5,split),common_row(2,split)],
                PEER[2]: [sample_row(7,75,8,occurrences),sample_row(6,76,9,[[3,digest(500)]])]}
    deadline = monotonic()+10
    target = {"id":"sample.neutral"}
    folder = Path("/neutral")
    opened = (doc,film,model,tuple(extent),lowered,[],[],b"neutral package",b"neutral PE",folder,None)
    with monkeypatch.context() as m:
        common_inputs = (film,lowered[3],codes)
        m.setattr(point,"source_demands",owned_source("point",common_inputs,(point_demand,4)))
        m.setattr(quad,"source_demands",owned_source("quad",common_inputs,quad_demand))
        m.setattr(sampled,"demands",owned_source("sampled",inputs,selected))
        m.setattr(shipping,"film_source",lambda *_: b"neutral source")
        m.setattr(shipping,"members",SimpleNamespace(sha=rs.sha,member=lambda *_: b"neutral manifest"))
        prepared = shipping._campaign_profile_demand(target,folder,profile,{},authority,opened,deadline,object())
    assert sorted(calls) == ["point","quad","sampled"]
    assert prepared["demand"]["peers"] == expected

    def receipts(role):
        entries = [dict(row,linux_dxil_sha256=digest(601),canonical_ir_sha256=digest(602)) for row in expected[role]]
        metrics = dict(distinct_compiles=len(entries),matched_slots=len(entries),
                       wall_seconds_since_first_replay=0.1,peak_single_tool_rss_kib=1)
        if role == PEER[2]:
            return dict(extent=extent,source=source,records=entries,metrics=dict(metrics,distinct_compiles=1),seconds=0.1)
        family = "point-shadow" if role == PEER[0] else "quad-fracture"
        primary = dict(primary_compiles=1,primary_comparisons=1) if role == PEER[0] else {}
        return dict(format=f"nodewerk.{family}-program-replay",version=1,extent=extent,
                    source_digest=source,programs=entries,metrics=metrics,**primary)

    def join(candidate,proof,*,qualification=True):
        return shipping.join_profile_stencil_proof(candidate,proof,qualification=qualification,
                                                    candidate=not qualification,expires=deadline)

    proof = {role:receipts(role) for role in PEER}
    assert join(prepared,proof) == proof
    for role in PEER:
        key = "records" if role == PEER[2] else "programs"
        for change in ("reorder","binding","actual-digest"):
            bad = deepcopy(proof)
            rows = bad[role][key]
            if change == "reorder":
                rows.reverse()
            elif change == "actual-digest":
                rows[0]["windows_dxil_sha256"] = digest(601)
            elif role == PEER[2]:
                rows[0].update(local_slot=24,root=99,table=300,occurrences=[[8,digest(700)]],expected_program=19)
            else:
                tag = "policy_digest" if role == PEER[0] else "recipe_sha256"
                rows[0]["binding"] = cue_binding(6,tag,800)
            with pytest.raises(ValueError,match="campaign ordered source binding or actual slot differs"):
                join(prepared,bad)

    # Ordinary/candidate v1/v2 reductions keep their existing normalized slot
    # semantics: this new campaign rule is deliberately not applied to them.
    ordinary = {k:v for k,v in prepared.items() if k != "rgt1"}
    ordinary["demand"] = dict(prepared["demand"],peers={
        role: sorted(({k:row[k] for k in ("slot","entry","hlsl_sha256","windows_dxil_sha256")} for row in rows),
                     key=lambda row:(row["slot"],row["entry"])) for role,rows in expected.items()})
    reversed_proof = deepcopy(proof)
    for role in PEER:
        reversed_proof[role]["records" if role == PEER[2] else "programs"].reverse()
    assert join(ordinary,reversed_proof,qualification=False) is None


def test_film_local_campaign_seals_before_replaying_one_reopen(monkeypatch):
    _check_film_local_campaign_ordered_peer_bindings(monkeypatch)
    import time
    import ci.film_local_delivery as local
    from hashlib import sha256
    from types import SimpleNamespace

    folder=Path("/candidate/24/production/neutral")
    request=Path("/candidate/candidate-verifier/neutral/request.json")
    raw=b"owner-authored request"
    index=b"authenticated packet index"
    opened=object()
    demand=object()
    replay=object()
    target={"slug":"neutral"}
    profile=shipping.PROFILES[0]
    profile_record={}
    receipt="1"*64
    authority={"artifact":{"index_sha256":sha256(index).hexdigest()},"receipt_sha256":receipt}
    deadline=time.monotonic()+10
    touched=[]
    observed=[index,receipt,raw]

    def reopen(*args,**kwargs):
        assert args == (target,folder,profile,profile_record)
        assert kwargs == dict(replay_authority=authority,expires=deadline,_film_local=request)
        touched.append("open")
        return opened

    def project(*args):
        assert args == (target,folder,profile,profile_record,authority,opened,deadline,request)
        assert touched == ["open"]
        touched.append("project")
        return demand

    def seal(*args):
        assert args == (request.parent,raw,demand)
        assert touched == ["open","project"]
        touched.append("seal")

    def compare(*args,**kwargs):
        assert args == (target,folder,profile,opened)
        assert kwargs["expires"] == deadline and kwargs["replay_authority"] is authority
        assert 0 < kwargs["sampled_remaining"] <= 1
        assert touched == ["open","project","seal"]
        touched.append("actual")
        return replay

    monkeypatch.setattr(local,"production",SimpleNamespace(RECEIPT=shipping.RECEIPT,_reopen_film_structure=reopen,
        _campaign_profile_demand=project,seal_profile_stencil_demand=seal,_verify_reopened_film=compare))
    def request_bytes(*_):
        return raw if len(touched) == 0 else observed[2]

    monkeypatch.setattr(local,"worker_record_bytes",request_bytes)
    monkeypatch.setattr(local,"worker_record_sha",lambda *_:observed[1])
    monkeypatch.setattr(local.local,"_bounded_packet_member",lambda *_:observed[0])
    args=(target,folder,profile,profile_record,authority,request,deadline,1)
    assert local._verify_campaign_fhd(*args) is replay
    assert touched == ["open","project","seal","actual"]
    for i in range(len(observed)):
        touched.clear()
        old,observed[i]=observed[i],None if i == 1 else b"foreign"
        with pytest.raises(ValueError,match="sealed demand inputs changed"):
            local._verify_campaign_fhd(*args)
        observed[i]=old
        assert touched == ["open","project"]


@pytest.mark.skipif(sys.platform!="linux",reason="film-local receiver owns Unix process groups")
def test_film_local_campaign_parent_joins_both_retired_records(tmp_path):
    import time
    import ci.film_local_delivery as local
    from ci.linux_owned import Command, LinuxOwner
    folder=tmp_path/"neutral"
    folder.mkdir()
    receipt="1"*64
    artifact={"id":"24","sha256":"2"*64,"index_sha256":"3"*64}
    ctx={"source":"4"*40,"tree":"5"*40,"run":"12","attempt":"1",
         "plan_id":"6"*64,"repository":"Bateriusz/nodewerk"}
    deadline=time.monotonic()+10
    row=dict(context=ctx,target="neutral",role="FHD",artifact=artifact["id"],archive=artifact["sha256"],
             index=artifact["index_sha256"],input=receipt,deadline=deadline)
    raw=shipping.encode(row)
    authority=local._candidate_profile_authority(ctx,"sample.neutral",receipt,artifact)
    extent=shipping.PROFILES[0]["extent"]
    demand=dict(authority=authority,extent=extent,rgt1=None,
                demand=dict(binding={},source_digest="sha256:v1:"+"7"*64,stencils=[],peers={}))
    result=dict(row,demo={"target":"sample.neutral","receipt":receipt},proof=None)
    records={
        shipping.DEMAND_RECORD:shipping.encode(dict(request_sha256=rs.sha(raw),prepared=demand)),
        "result.json":shipping.encode(result)}
    # The tests isolate the ordinary bounded owner and real parent parser/join;
    # these tiny subprocesses are stand-ins for native shader replay.
    def run(items):
        code="from pathlib import Path\n"
        for name,data in items.items():
            code+=f"Path({name!r}).write_bytes({data!r})\n"
        code+="print('neutral worker retired')"
        cmd=Command("candidate-neutral",[sys.executable,"-B","-c",code],folder,os.environ.copy(),3,
            lambda:local._receive_campaign_fhd(folder,row,[folder/"sampled-clock.json"],raw,authority),deadline)
        return LinuxOwner(4,1).run([cmd],workers=1)

    assert run(records) == [(result["demo"],{})]
    for bad in ({shipping.DEMAND_RECORD:b"{}", "result.json":records["result.json"]},
                {shipping.DEMAND_RECORD:records[shipping.DEMAND_RECORD]},
                {"result.json":records["result.json"]},
                dict(records, **{"result.json":shipping.encode(dict(result,proof={"foreign":True}))})):
        for name in records:
            (folder/name).unlink(missing_ok=True)
        with pytest.raises((OSError,ValueError)):
            run(bad)


@pytest.mark.skipif(sys.platform!="linux",reason="film-local receiver owns Unix process groups")
@pytest.mark.parametrize("case",["complete","actual-slot","missing-film","gallery","freshness","sibling","late-fault"])
def test_film_local_rgt1_controller(tmp_path,monkeypatch,case):
    """Use the live controller/owner/join with file-backed neutral worker records."""
    import time
    from contextlib import nullcontext
    import runpy
    from types import SimpleNamespace
    import ci.film_local_delivery as local
    from ci import runner_budget
    import product_plan
    import retained_v12_delivery as typed

    fx=runpy.run_path(str(ROOT/"fixtures/nwp-retained-v12-geometry-tables/delivery_replay_control.py"))
    slugs=local.local.SLUGS
    base="7"*40
    source="4"*40
    extent=shipping.PROFILES[0]["extent"]
    selection={"pr":local.RGT1_PR,"source_ref":local.RGT1_REF,"targets":["sample."+s for s in slugs]}
    plan=dict(version=1,revision=source,tree="5"*40,id="6"*64,delivery="film-local",film_local=selection)
    for key,value in dict(GITHUB_REPOSITORY=local.REPOSITORY,GITHUB_RUN_ID="12",GITHUB_RUN_ATTEMPT="1",
                          GITHUB_ACTIONS="true",GITHUB_EVENT_NAME="workflow_dispatch",GITHUB_REF=local.RGT1_REF,
                          GITHUB_SHA=source,GITHUB_WORKFLOW_REF=f"{local.REPOSITORY}/{local.WORKFLOW}@{local.RGT1_REF}",
                          PLAN=json.dumps(plan),GH_TOKEN="neutral-test").items():
        monkeypatch.setenv(key,value)
    output=tmp_path/"outputs"
    monkeypatch.setenv("GITHUB_OUTPUT",str(output))
    ctx=local.context(plan)
    candidate={key:selection[key] for key in ("pr","source_ref")}
    candidate.update(role=local.service.LOCAL_PR_ROLE,base=base)
    packet=tmp_path/"24"
    pack=packet/"production"
    art={"id":"24","sha256":rs.sha(b"neutral offline ZIP")}
    profiles={}
    for slug in slugs:
        folder=pack/slug
        folder.mkdir(parents=True)
        authority=local._candidate_profile_authority(ctx,"sample."+slug,"0"*64,art)
        members=dict(target=authority["target"],profile="FHD",graph_member="source/neutral.nwgraph",
            graph_raw=b"neutral graph",package_raw=b"neutral NWP",pe_raw=b"neutral PE",manifest_raw=b"neutral manifest")
        _,members=fx["synthetic_inventory"](authority,members)
        (folder/shipping.RECEIPT).write_bytes(members["receipt_raw"])
        profiles[slug]=members
    gallery=packet/"pair"
    gallery.mkdir()
    (gallery/"neutral").write_bytes(b"gallery-pair boundary fixture")
    doc=dict(ctx,production=candidate,files=[dict(path="pair/neutral",sha256=rs.sha(b"gallery-pair boundary fixture"),
                                               bytes=len(b"gallery-pair boundary fixture"))])
    index=packet/local.local.INDEX
    index.write_bytes(shipping.encode(doc))
    art["index_sha256"]=rs.sha(index.read_bytes())
    anchors=dict(id=art["id"],archive=art["sha256"],index=art["index_sha256"],launcher="8"*64)
    for key,value in anchors.items():
        monkeypatch.setenv("FILM_LOCAL_"+key.upper(),value)
    events=[]
    names=(*slugs,"gallery")

    class Api:
        def __init__(self,repository,token,*,expires):
            assert (repository,token)==(local.REPOSITORY,"neutral-test")
            self.expires=expires
        def get(self,path):
            if path=="/git/ref/heads/main":
                events.append("freshness")
                return {"object":{"sha":"9"*40 if case=="freshness" and events.count("freshness")==2 else base}}
            if path=="/pulls/"+local.RGT1_PR:
                repo={"full_name":local.REPOSITORY}
                return dict(number=int(local.RGT1_PR),state="open",head=dict(repo=repo,sha=source,ref=local.RGT1_REF[11:]),
                            base=dict(repo=repo,sha=base,ref="main"))
            if path=="/git/commits/"+source:
                return dict(sha=source,tree={"sha":ctx["tree"]})
            assert path=="/actions/runs/12"
            repo={"full_name":local.REPOSITORY}
            return dict(id=12,run_attempt=1,event="workflow_dispatch",path=local.WORKFLOW,head_sha=source,
                head_branch=local.RGT1_REF[11:],repository=repo,head_repository=repo,
                status="in_progress",run_started_at="2026-12-16T00:00:00Z")
        def all_items(self,path,key):
            assert (path,key)==("/actions/runs/12/artifacts","artifacts")
            return [dict(id=24,name=f"film-local-{source}-12-1",expired=False,size_in_bytes=20,
                created_at="2026-12-16T00:00:01Z",digest="sha256:"+art["sha256"],
                workflow_run=dict(id=12,head_sha=source))]

    def check_plan(value):
        assert value==plan

    def verify_index(folder,digest,deadline,*,expected_candidate=True):
        assert folder==packet and expected_candidate and rs.sha(index.read_bytes())==digest
        return json.loads(index.read_bytes())

    monkeypatch.setattr(local.service,"GitHubAPI",Api)
    monkeypatch.setattr(product_plan,"check",check_plan)
    monkeypatch.setattr(shipping,"git",lambda *args: b"" if args[1:]==("merge-base","--is-ancestor",base,source)
                        else pytest.fail("unexpected checkout command"))
    monkeypatch.setattr(local,"handoff_scratch",lambda owned:nullcontext(tmp_path))
    monkeypatch.setattr(local,"download",lambda api,record,scratch,end:packet)
    def check_packet(folder,context,digest,deadline):
        assert context==ctx
        verify_index(folder,digest,deadline)

    monkeypatch.setattr(local,"check_qualification_packet",check_packet)
    monkeypatch.setattr(local.local,"verify",verify_index)
    monkeypatch.setattr(runner_budget,"build_slots",lambda:4)
    monkeypatch.setattr(runner_budget,"linux_available_memory",lambda:16<<30)
    cxx=tmp_path/"compiler-stub"
    cxx.write_text(f"#!{sys.executable}\nimport sys\nfrom pathlib import Path\nPath(sys.argv[-1]).write_bytes(b'neutral helper')\n")
    cxx.chmod(0o700)
    monkeypatch.setattr(compiler,"_nw02_digest_compiler",lambda:str(cxx))
    monkeypatch.setattr(compiler,"_nw02_digest_sources",lambda:[])

    work=tmp_path/"candidate-verifier"
    real_join=local.check_worker_result

    def joined(folder,row,accounts,**kwargs):
        with pytest.raises(ProcessLookupError):
            os.killpg(int((folder/"started").read_text()),0)
        result=real_join(folder,row,accounts,**kwargs)
        events.append("joined:"+row["target"])
        if case=="late-fault" and row["target"]==slugs[0]:
            (folder/"joined-ns").write_text(str(time.monotonic_ns()))
            # Finish remains in the first arm's real parent callback. Confirm
            # the second arm has exited (without reaping it) before allowing
            # LinuxOwner to finish its current scan and consider queued work.
            stop=time.monotonic()+5
            while time.monotonic()<stop:
                started=work/slugs[1]/"started"
                if started.is_file() and (pid:=started.read_text()):
                    exit_info=os.waitid(os.P_PID,int(pid),os.WEXITED|os.WNOHANG|os.WNOWAIT)
                    if exit_info is not None:
                        assert (exit_info.si_code,exit_info.si_status)==(os.CLD_EXITED,19)
                        break
                time.sleep(.005)
            else:
                pytest.fail("second group did not exit after the first joined")
        return result

    def final_packet(folder,context,binding,root,pins,deadline,*,qualification):
        assert (folder,context,root,pins,qualification)==(packet,ctx,pack,anchors,True)
        assert set(events)=={"freshness",*("joined:"+s for s in names)}
        assert binding==dict(production=candidate,demos=[
            dict(target="sample."+s,receipt=rs.sha(profiles[s]["receipt_raw"])) for s in slugs])
        assert not output.exists()
        events.append("metadata")

    monkeypatch.setattr(local,"check_worker_result",joined)
    monkeypatch.setattr(local,"verify_packet_metadata",final_packet)

    worker=r"""
import json,os,subprocess,sys,time
from pathlib import Path
request=Path(sys.argv[1])
case,first,second,demand,result,record=sys.argv[2:]
row=json.loads(request.read_bytes())
folder=request.parent
(folder/'started').write_text(str(os.getpgrp()))
assert os.getpid()==os.getpgrp() and not set(os.environ)&{'GH_TOKEN','GITHUB_TOKEN'}
if case=='sibling' and row['target']==first:
    child=subprocess.Popen([sys.executable,'-c','import time; time.sleep(20)'])
    (folder/'descendant').write_text(str(child.pid))
    child.wait()
    raise SystemExit(90)
if case=='sibling' and row['target']==second:
    witness=folder.parent/first/'descendant'
    stop=time.monotonic()+5
    while not witness.is_file() or not witness.read_text():
        assert time.monotonic()<stop
        time.sleep(.01)
    raise SystemExit(17)
if case=='late-fault' and row['target']==second:
    witness=folder.parent/first/'joined-ns'
    stop=time.monotonic()+5
    while not witness.is_file() or not witness.read_text():
        assert time.monotonic()<stop
        time.sleep(.01)
    now=time.monotonic_ns()
    assert now>=int(witness.read_text())
    (folder/'faulted-ns').write_text(str(now))
    raise SystemExit(19)
if demand: (folder/record).write_text(demand)
if row['target']=='theta':
    now=time.monotonic()
    (folder/'clock-pending').write_text(json.dumps(dict(start=now,end=now)))
    (folder/'clock-pending').replace(folder/'sampled-clock.json')
if result: (folder/'result.json').write_text(result)
"""

    def command(mode,request):
        assert mode=="verify-candidate", "RGT1 controller must not launch a second demand command"
        raw=request.read_bytes()
        row=json.loads(raw)
        slug=row["target"]
        assert request.parent.parent==work
        demo=None
        demand=""
        if slug=="gallery":
            assert row["input"]==shipping.digest([dict(doc["files"][0],path="neutral")])
            proof=dict(distinct_compiles=5,matched_slots=7 if case=="gallery" else 8)
        else:
            assert row["input"]==rs.sha(profiles[slug]["receipt_raw"])
            authority=local._candidate_profile_authority(ctx,"sample."+slug,row["input"],art)
            demo=dict(target="sample."+slug,receipt=row["input"])
            proof=None
            rgt1=None
            ordinary=dict(binding={},source_digest="sha256:v1:"+"a"*64,stencils=[],peers={})
            if slug=="theta":
                ordinary=None
                rgt1,proof=fx["neutral_controller_proof"](authority,profiles[slug],extent,row["deadline"])
                if case=="actual-slot":
                    for name in (typed.ROLE,typed.SAMPLED):
                        proof["roles"][name]["records"][0]["slot"]-=1
                    shipping._campaign_replay_roles(proof)  # Valid envelope, wrong actual slot.
                if case=="complete":
                    from raster_mesh_topology_verify import ROLE as TOPOLOGY
                    from raster_subdivision_verify import ROLE as STENCIL
                    clean_roles=proof["roles"]
                    shipping._campaign_replay_roles(proof)
                    with pytest.raises(ValueError):
                        shipping.program_replay_roles(proof)
                    wrong_cases=[
                        dict(proof,format="nodewerk.linked-program-replays"),
                        dict(proof,roles={typed.ROLE:clean_roles[typed.ROLE]}),
                        *(dict(proof,roles={**clean_roles,role:{}}) for role in (STENCIL,TOPOLOGY)),
                    ]
                    for bad in wrong_cases:
                        with pytest.raises(ValueError):
                            shipping._campaign_replay_roles(bad)
            demand=shipping.encode(dict(request_sha256=rs.sha(raw),
                prepared=dict(authority=authority,extent=extent,demand=ordinary,rgt1=rgt1))).decode()
        result="" if case=="missing-film" and slug==slugs[0] else shipping.encode(dict(row,demo=demo,proof=proof)).decode()
        return [sys.executable,"-B","-c",worker,str(request),case,*slugs[:2],demand,result,shipping.DEMAND_RECORD]

    monkeypatch.setattr(local,"worker_command",command)
    errors={"actual-slot":"missing or changed source-selected actual slot","missing-film":"result.json",
            "gallery":"incomplete gallery verifier result","freshness":"closed, stale, foreign or mismatched",
            "sibling":"command exited 17","late-fault":"command exited 19"}
    if case=="complete":
        local.dispatch("receive")
        assert output.read_text().splitlines()==[f"{k}={v}" for k,v in anchors.items()]
        assert events[-2:]==["metadata","freshness"]
    else:
        with pytest.raises((OSError,ValueError,RuntimeError),match=errors[case]):
            local.dispatch("receive")
        assert not output.exists()
        assert ("metadata" in events)==(case=="freshness")
        if case in ("sibling","late-fault"):
            assert {f.parent.name for f in work.glob("*/started")}==set(slugs[:2])
            for slug in slugs[:2]:
                with pytest.raises(ProcessLookupError):
                    os.killpg(int((work/slug/"started").read_text()),0)
        if case=="sibling":
            descendant=int((work/slugs[0]/"descendant").read_text())
            with pytest.raises(ProcessLookupError):
                os.kill(descendant,0)
        if case=="late-fault":
            assert events==["freshness","joined:"+slugs[0]]
            first,second=(work/slug for slug in slugs[:2])
            assert (first/shipping.DEMAND_RECORD).is_file() and (first/"result.json").is_file()
            joined_ns=int((first/"joined-ns").read_text())
            faulted_ns=int((second/"faulted-ns").read_text())
            assert 0<joined_ns<=faulted_ns
            print(f"late fault: first joined at {joined_ns} ns, sibling failed at {faulted_ns} ns")


def test_owned_zero_stencil_demand_never_invokes_helper_or_lowers_source(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import nwp_raster_grouped as wire
    (tmp_path / "FHD").mkdir()
    (tmp_path / "FHD/film.nwp").write_bytes(b"fixture")
    model = SimpleNamespace(parameters=[],root_signatures=[],initialization=[])
    monkeypatch.setattr(nwp,"decode_package",lambda raw,*,allow_dev:model)
    assert wire.stencil_fingerprints(model.parameters,model.root_signatures,model.initialization) == []
    def must_not_call(*_):
        pytest.fail("untyped package ran expensive source replay or golden helper")
    monkeypatch.setattr(shipping,"read_film",must_not_call)
    profile = shipping.PROFILES[0]
    prepared = shipping._profile_stencil_demand({},tmp_path,profile,{"plan":"a"*64},helper_scope=must_not_call)
    assert prepared["demand"] is None
    shipping.seal_profile_stencil_demand(tmp_path,b"request",prepared)
    assert shipping.receive_profile_stencil_demand(tmp_path,b"request",prepared["authority"],profile) == prepared
    with pytest.raises(ValueError,match="foreign sealed source demand request"):
        shipping.receive_profile_stencil_demand(tmp_path,b"stale request",prepared["authority"],profile)


def _rpt5_topology_only_source(path, tessellation=(10,10,7), *, linked=False, master_begin=0):
    from offline_rpt5_sealed_linux import topology_only_source_text
    path.write_text(topology_only_source_text(tessellation,linked=linked,master_begin=master_begin),encoding="utf-8")
    return path


def test_rpt5_topology_only_linked(tmp_path, codec_dxc, plan, monkeypatch):
    from nwp_raster_grouped import STENCIL_TYPE
    import nwp_raster_mesh_topology as topology
    from raster_shader_verify import RasterShaderReplay
    from test_nw06_raster_package import encode_invalid

    out = tmp_path / "linked-topology"
    source = out / "source"
    source.mkdir(parents=True)
    leaves = tuple(_rpt5_topology_only_source(source / name, tess, linked=True, master_begin=begin)
                   for name,tess,begin in (("peer-a.nwgraph",(10,10,7),0),("peer-b.nwgraph",(10,7,10),4800)))
    base = ROOT / "fixtures/whole_film"
    master = (base / "signal.nwgraph").read_text(encoding="utf-8")
    for child in leaves:
        master = master.replace('"lantern.production.json"', '"' + child.name + '"', 1)
    master = master.replace("  param local_start 4800\n","  param local_start 0\n")
    (source / "linked.nwgraph").write_text(master,encoding="utf-8")
    # signal.song.json has one authored SOPHO-B control peer; keep the exact
    # original audio and its declared hash rather than substituting a score.
    for name in ("signal.song.json", "sopho-b-control-00.json"):
        shutil.copyfile(base / name, source / name)
    target = {"id":"fixture.rpt5-topology-only", "kind":"film", "graph":"linked.nwgraph"}
    document,film = shipping.read_film(target,out)
    profile = shipping.PROFILES[0]
    exported = tmp_path / "linked-topology-build"
    report = whole.export(document,exported,dxc="synthetic-codec-test",generic_assets=True,render_profile="1080p")
    raw = (exported / "film.nwp").read_bytes()
    model = nwp.decode_package(raw,allow_dev=False)
    assert not any(p.type == STENCIL_TYPE for p in model.parameters)
    owners = topology.fingerprints(model.parameters,model.root_signatures,model.initialization)
    a,b = (next(p for p in model.parameters if p.parameter_id == row["owner"]) for row in owners)
    assert len(a.value) == len(b.value) and a.value[:-24] != b.value[:-24]
    assert all(row["normal_mode"] == 1 and row["groups"] == 180 for row in owners)
    sealed = {s.shader_id:s.blob for s in model.shaders if s.entry_point == topology.ENTRY}
    assert sorted(sealed) == sorted(row["shader"] for row in owners)

    def install(package):
        image = pe(package)
        parsed = dict(report,delivery_state="whole-film-executable",native_assets_verified=True,
                      package_bytes=len(package),package_sha256=rs.sha(package),
                      executable_bytes=len(image),executable_sha256=rs.sha(image))
        dest = out / "FHD"
        dest.mkdir(exist_ok=True)
        for name,value in (("film.nwp",package),("nodewerk-player.exe",image),
                           ("composition.json",shipping.encode(parsed))):
            (dest / name).write_bytes(value)
        (out/shipping.RECEIPT).write_bytes(shipping.encode({"package_sha256":rs.sha(package),
            "files":shipping.inventory(out,excluded=(shipping.RECEIPT,))}))
        return {key:plan[key] for key in ("repository","source","tree","run","attempt")} | {
            "target":target["id"],"profile":"FHD","receipt_sha256":shipping.members.sha(out/shipping.RECEIPT),
            "artifact":{"id":"4242","sha256":"e"*64}}

    observed = []
    def fixture_verify(self, *, hlsl, slot, actual_dxil, mesh_shape, **kwargs):
        assert kwargs["entry_point"] == topology.ENTRY and mesh_shape == (1,1922,2136,11520,1)
        assert "float3 normal=0;" in hlsl and "Load2(" not in hlsl and "rsqrt(" not in hlsl
        if actual_dxil != sealed[slot]:
            raise ValueError("foreign sealed topology DXIL at an actual slot")
        observed.append(slot)
        key = (hlsl,mesh_shape)
        if key not in self.compiled:
            self.compiled[key] = True
            self.tooling.compile_count += 1
        self.tooling.checked_slots += 1
        return dict(windows_dxil_sha256=rs.sha(actual_dxil),linux_dxil_sha256=rs.sha(actual_dxil),
                    canonical_ir_sha256=rs.sha(hlsl.encode()))
    monkeypatch.setattr(RasterShaderReplay,"verify",fixture_verify)
    authority = install(raw)
    row = {"role":shipping.FILM_ROLE,"extent":profile["extent"],"inbox_imports":[],"shared_build":"shared-film-build"}
    proof = shipping.verify_film(target,out,profile,row,replay_authority=authority)
    assert proof["version"] == 2 and list(proof["roles"]) == [topology.TYPE]
    receipt = proof["roles"][topology.TYPE]
    assert receipt["matched_slots"] == 2 and receipt["distinct_compiles"] == 1 and observed == list(sealed)
    demand = shipping._profile_stencil_demand(target,out,profile,authority)
    assert not demand["demand"]["stencils"] and len(demand["demand"]["topology"]) == 2
    shipping.join_profile_stencil_proof(demand,proof)

    slot_swap = deepcopy(proof)
    one,two = slot_swap["roles"][topology.TYPE]["records"]
    one["shader"],two["shader"] = two["shader"],one["shader"]
    with pytest.raises(ValueError,match="owner/slot coverage"):
        shipping.join_profile_stencil_proof(demand,slot_swap)

    # Raw parameter relocation authenticates each cue, even at equal size.
    owner_swap = replace(model,parameters=[replace(p,value=b.value) if p == a else replace(p,value=a.value)
                                          if p == b else p for p in model.parameters])
    with monkeypatch.context() as unauthorized_encoding:
        bad_owners = encode_invalid(owner_swap,unauthorized_encoding)
    assert bad_owners != raw
    valid, diagnostics = nwp.validate_package_bytes(bad_owners,allow_dev=False)
    assert not valid and any(d["code"] == "package_raster_schedule" and
                             d["message"] == "mesh topology names a foreign owner" for d in diagnostics), diagnostics

    # Structurally valid swapped data with the original cue IDs must fail
    # independent authenticated-source verification, not just wire validation.
    body_swap = replace(model,parameters=[replace(p,value=b.value[:-24]+a.value[-24:]) if p == a else
                                        replace(p,value=a.value[:-24]+b.value[-24:]) if p == b else p
                                        for p in model.parameters])
    bad_body = nwp.encode_package(body_swap)
    assert bad_body != raw and nwp.decode_package(bad_body,allow_dev=False)
    with pytest.raises(ValueError,match="whole-film source/score/resources/commands differ from independent lowering"):
        shipping.verify_film(target,out,profile,row,replay_authority=install(bad_body))


def test_rpt5_candidate_fails_without_sealed_actual_program_proof(tmp_path, codec_dxc, plan, monkeypatch):
    from raster_subdivision_verify import ROLE
    from nwp_raster_grouped import STENCIL_ENTRY
    from nwp_raster_mesh_topology import ENTRY as TOPOLOGY_ENTRY, TYPE as TOPOLOGY
    from raster_shader_verify import RasterShaderReplay

    target = shipping.selected(plan,"sample.candytron")
    out = tmp_path / "delivery"
    out.mkdir()
    shipping.stage_sources(ROOT,target,out)
    document,film = shipping.read_film(target,out)
    profile = shipping.PROFILES[0]
    exported = tmp_path / "FHD-export"
    report = whole.export(document,exported,dxc="synthetic-codec-test",generic_assets=True,render_profile="1080p")
    raw = (exported / "film.nwp").read_bytes()
    model = nwp.decode_package(raw,allow_dev=False)
    slot, = (row for row in model.shaders if row.entry_point == STENCIL_ENTRY)
    mesh_slot, = (row for row in model.shaders if row.entry_point == TOPOLOGY_ENTRY)
    expected = {row.shader_id:row.blob for row in (slot,mesh_slot)}

    def install(raw):
        image = pe(raw)
        form = dict(report, delivery_state="whole-film-executable", native_assets_verified=True,
                    package_bytes=len(raw), package_sha256=rs.sha(raw), executable_bytes=len(image),
                    executable_sha256=rs.sha(image))
        dest = out / "FHD"
        dest.mkdir(exist_ok=True)
        for name,value in (("film.nwp",raw),("nodewerk-player.exe",image),("composition.json",shipping.encode(form))):
            (dest/name).write_bytes(value)
        # Re-seal all producer-controlled byte identities, not an independent proof.
        (out/shipping.RECEIPT).write_bytes(shipping.encode({"package_sha256":rs.sha(raw),
            "files":shipping.inventory(out,excluded=(shipping.RECEIPT,))}))
        return {key:plan[key] for key in ("repository","source","tree","run","attempt")} | {
            "target":target["id"],"profile":"FHD","receipt_sha256":shipping.members.sha(out/shipping.RECEIPT),
            "artifact":{"id":"123","sha256":"e"*64}}

    authority = install(raw)
    row = {"role":shipping.FILM_ROLE,"extent":profile["extent"],"inbox_imports":[],"shared_build":"shared-film-build"}
    with pytest.raises(ValueError,match="artifact authority"):
        shipping.verify_film(target,out,profile,row)
    observed = []

    def fixture_verify(self, *, hlsl, slot: int, actual_dxil, stencil_count=None, mesh_shape=None, **kwargs):
        assert hlsl
        if kwargs["entry_point"] == STENCIL_ENTRY:
            assert stencil_count == 1026 and mesh_shape is None
        else:
            assert kwargs["entry_point"] == TOPOLOGY_ENTRY and mesh_shape == (7,1026,1184,6144,0)
        observed.append(slot)
        if actual_dxil != expected[slot]:
            raise ValueError("valid fixture storage cannot substitute actual program bytes")
        self.tooling.checked_slots += 1
        self.tooling.compile_count += 1
        return dict(windows_dxil_sha256=rs.sha(actual_dxil), linux_dxil_sha256=rs.sha(actual_dxil),
                    canonical_ir_sha256=rs.sha(hlsl.encode()))

    monkeypatch.setattr(RasterShaderReplay,"verify",fixture_verify)
    envelope = shipping.verify_film(target,out,profile,row,replay_authority=authority)
    prepared = shipping._profile_stencil_demand(target,out,profile,authority)
    shipping.join_profile_stencil_proof(prepared,envelope)
    with pytest.raises(ValueError,match="missing or unexpected sealed stencil proof"):
        shipping.join_profile_stencil_proof(prepared,None)
    altered = deepcopy(envelope)
    altered["roles"][ROLE]["binding"]["artifact"] = {"id":"124","sha256":"e"*64}
    with pytest.raises(ValueError,match="artifact binding"):
        shipping.join_profile_stencil_proof(prepared,altered)
    altered = deepcopy(envelope)
    altered["roles"][ROLE]["binding"]["graph_sha256"] = "0"*64
    with pytest.raises(ValueError,match="artifact binding"):
        shipping.join_profile_stencil_proof(prepared,altered)
    altered = deepcopy(envelope)
    altered["roles"][ROLE]["mode"] = "standalone"
    with pytest.raises(ValueError,match="receipt mode"):
        shipping.join_profile_stencil_proof(prepared,altered)
    proof = shipping.program_replay_roles(envelope)[ROLE]
    assert proof["binding"]["package_sha256"] == rs.sha(raw)
    mesh_proof = shipping.program_replay_roles(envelope)[TOPOLOGY]
    assert envelope["version"] == 2 and mesh_proof["records"][0]["shader"] == mesh_slot.shader_id
    assert proof["matched_slots"] == mesh_proof["matched_slots"] == 1 and observed == [slot.shader_id,mesh_slot.shader_id]
    without_topology = dict(envelope,version=1,roles={ROLE:proof})
    with pytest.raises(ValueError,match="missing or unexpected sealed mesh topology proof"):
        shipping.join_profile_stencil_proof(prepared,without_topology)
    from test_nw06_retained_sampled_recipe_controls import source_blob
    donor = source_blob("valid different codec fixture", "cs_6_0")
    for damaged, expected_calls in ((slot,[slot.shader_id]), (mesh_slot,[slot.shader_id,mesh_slot.shader_id])):
        assert donor != damaged.blob
        observed.clear()
        changed = replace(model,shaders=[replace(s,blob=donor) if s == damaged else s for s in model.shaders])
        authority = install(nwp.encode_package(changed))
        with pytest.raises(ValueError,match="fixture storage cannot substitute actual program bytes"):
            shipping.verify_film(target,out,profile,row,replay_authority=authority)
        assert observed == expected_calls
    mesh, = (p for p in model.parameters if p.type == TOPOLOGY)
    altered = bytearray(mesh.value)
    altered[4108 + 24576 + 32768 + 4] ^= 1  # Finite, in-domain UV; structurally valid but not authored.
    changed = replace(model, parameters=[replace(p,value=bytes(altered)) if p == mesh else p for p in model.parameters])
    authority = install(nwp.encode_package(changed))
    with pytest.raises(ValueError,match="source/score/resources/commands differ"):
        shipping.verify_film(target,out,profile,row,replay_authority=authority)


def _rpt5_static_pe(manifest):
    """Structure-only PE control, with no executable behavior."""
    data = bytearray(1536)
    data[:2] = b"MZ"
    struct.pack_into("<I",data,0x3c,0x80)
    struct.pack_into("<4sHHIIIHH",data,0x80,b"PE\0\0",0x8664,2,0,0,0,240,2)
    optional = 0x98
    for fmt,offset,value in (("<H",0,0x20b),("<I",16,0x1000),("<I",32,4096),("<I",36,512),
                             ("<I",56,12288),("<I",60,512),("<I",108,16)):
        struct.pack_into(fmt,data,optional+offset,value)
    struct.pack_into("<II",data,optional+120,0x2000,40)
    struct.pack_into("<II",data,optional+112+12*8,0x2028,16)
    for i,(name,va,raw,flags) in enumerate(((b".text",0x1000,512,0x60000020),(b".rdata",0x2000,1024,0x40000040))):
        struct.pack_into("<8sIIIIIIHHI",data,optional+240+40*i,name,512,va,512,raw,0,0,0,0,flags)
    struct.pack_into("<IIIII",data,1024,0x2028,0,0,0x2040,0x2028)
    struct.pack_into("<QQ",data,1064,0x2050,0)
    data[1088:1101] = b"kernel32.dll\0"
    data[1106:1118] = b"ExitProcess\0"
    record_offset = 1152
    record = (exporter.MANIFEST_BINDING_HEAD,exporter._manifest_fnv64(manifest),exporter.MANIFEST_BINDING_TAIL)
    struct.pack_into("<QQQ",data,record_offset,*record)
    return data, optional, record_offset, record


def test_rpt5_standalone_requires_bound_loaded_pe_and_imports():
    from raster_subdivision_verify import _verify_standalone_pe
    manifest = b"canonical companion"
    data,optional,record_offset,record = _rpt5_static_pe(manifest)
    facts = {"retained":{"dependencies":["kernel32"]},"dependencies_source":"specialized-pe-imports"}
    _verify_standalone_pe(bytes(data),manifest,facts)
    with pytest.raises(ValueError,match="binding differs"):
        _verify_standalone_pe(bytes(data),manifest+b" ",facts)
    with pytest.raises(ValueError,match="closure differs"):
        _verify_standalone_pe(bytes(data),manifest,{**facts,"retained":{"dependencies":["user32"]}})
    for offset,value,reason in (
        (optional+32,0,"image or section alignment"),(optional+36,0,"image or section alignment"),
        (optional+56,0,"image or section alignment"),(optional+56,8192,"virtual image mapping"),
        (optional+16,0x2000,"executable section or entry"),(1040,0,"FirstThunk/IAT"),
        (1040,0x2048,"FirstThunk/IAT"),(optional+112+12*8,0,"address table")):
        changed = bytearray(data)
        struct.pack_into("<I",changed,offset,value)
        with pytest.raises(ValueError,match=reason):
            _verify_standalone_pe(bytes(changed),manifest,facts)
    duplicate = bytearray(data)
    struct.pack_into("<QQQ",duplicate,record_offset+24,*record)
    with pytest.raises(ValueError,match="binding differs"):
        _verify_standalone_pe(bytes(duplicate),manifest,facts)


def test_rpt5_frozen_generated_launcher_cpu_path_uses_actual_embedded_reader(tmp_path):
    """ELF CPU control: real embedded/frozen reader, renderer fails if touched."""
    if not sys.platform.startswith("linux") or shutil.which("c++") is None:
        pytest.skip("portable CPU control needs a Linux C++ compiler")
    from test_nw06_raster_generated_groups import SOURCE, structural_model
    model = structural_model(compiler.load_graph(SOURCE))
    package = nwp.encode_package(model)
    raw_sha = rs.sha(package)
    flags = dict(package_sha256=raw_sha,manifest_sha256="sha256:v1:"+"2"*64)
    marker = {"rpt5_frozen_asset_verification":exporter.FROZEN_RPT5_ASSET_VERIFICATION,
              "retained":{"runtime_implementations":["player.nw06.absolute-tick-camera"]},
              "timeline":{"ticks_per_second":48000,"frame_step_denominator":1,
                          "frame_step_numerator":800,"duration_ticks":4800}}
    mask = exporter._specialized_implementation_mask(marker)
    manifest = bytes.fromhex(rs.sha(exporter.optimizer.manifest_bytes(marker)))
    cpp = tmp_path / "launch.cpp"
    cpp.write_text(exporter.generate_player_source(**flags,manifest=marker))
    ordinary = exporter.generate_player_source(package_sha256="1"*64,
        manifest_sha256="sha256:v1:"+"2"*64,deferred_manifest_binding=True)
    assert rs.sha(ordinary.encode()) == "d0cabad736c498e937215df35ccea33167445f0fdf732947daa71dec4408cef3"
    assert "--verify-assets" not in ordinary
    stub = tmp_path / "include/player/package_player.h"
    stub.parent.mkdir(parents=True)
    stub.write_text("""#pragma once
#include "player/exit_codes.h"
#include <cstddef>
#include <cstdint>
#include <cstdlib>
namespace nw::player {
struct PlayerConfig {
    const char* window_title{};
    unsigned width{}, height{}, present_sync_interval{};
    bool query_optional_wave_ops{}, query_optional_fp16_shader_ops{}, query_optional_int64_shader_ops{};
    bool borderless_window{}, maximized_window{};
    std::uint64_t memory_budget_bytes{};
};
struct PackagePlayer {
    explicit PackagePlayer(const PlayerConfig&) { std::exit(105); }  // tripwire, no renderer linked
    static unsigned specialized_implementation_mask() { return @MASK@u; }
    ExitCode initialize(const std::uint8_t*, std::size_t) { return ExitCode::Success; }
    ExitCode renderAtTick(std::uint64_t) { return ExitCode::Success; }
    bool window_closed() const { return true; }
    ExitCode shutdown() { return ExitCode::Success; }
};
}
""".replace("@MASK@",str(mask)))
    common = ["c++","-std=c++20","-I",str(tmp_path/"include"),"-I",str(ROOT/"src"),
              "-DNW07_CAPTURE_CONTROLS=0","-DNW10_COMPACT_PACKAGE=0"]
    wrong = subprocess.run([*common,"-DNW05_FROZEN_EMBEDDED_SPECIALIZATION=0","-fsyntax-only",str(cpp)],
                           capture_output=True,text=True,timeout=30)
    assert wrong.returncode and "RPT5 CPU verification requires the frozen package/player ABI" in wrong.stderr
    elf = tmp_path / "launcher"
    compile_result = subprocess.run([*common,"-DNW05_FROZEN_EMBEDDED_SPECIALIZATION=1","-O1",str(cpp),
        str(ROOT/"src/player/embedded_package.cpp"),str(ROOT/"src/package/nwp_format.cpp"),"-o",str(elf)],
        capture_output=True,text=True,timeout=120)
    assert not compile_result.returncode, compile_result.stderr
    binary = elf.read_bytes()
    def arm(name,nwp_bytes,companion):
        path = tmp_path / name
        path.write_bytes(exporter.embed_package(binary,nwp_bytes,companion))
        path.chmod(0o500)
        return path
    def run(path,*args):
        return subprocess.run([str(path),*args],capture_output=True,timeout=5)
    positive = arm("exact",package,manifest)
    proof = run(positive,"--verify-assets")
    assert proof.returncode == 0 and not proof.stderr
    argv0_sha = rs.sha(str(positive).encode("ascii"))
    argv0_line = b"NW05_FROZEN_ASSETS_ARGV0_SHA256="
    assert proof.stdout.splitlines() == [b"NW05_LINK_MANIFEST_VERIFIED=1",f"NW05_RUNTIME_IMPLEMENTATION_MASK={mask}".encode(),
        argv0_line+argv0_sha.encode(),b"NW05_FROZEN_ASSETS=verified hardware:not_run package_sha256:"+raw_sha.encode()]
    for args in (("--verify-assets","--verify-assets"),("--verify-assets", "alternate.nwp"),("--verify-assets=alternate.nwp",)):
        result = run(elf,*args)  # bare image: command rejection must predate footer load
        assert result.returncode == 10 and not result.stdout
        assert result.stderr.splitlines() == [argv0_line+rs.sha(str(elf).encode()).encode(),b"NW05_FROZEN_ASSETS_INVALID_ARGS"]
    # Use the exact PE-receiver byte gate on the genuine linked portable control,
    # rather than creating a synthetic marker which the C++ linker may not emit.
    from raster_subdivision_verify import _frozen_loader_contract, _frozen_stream, _verify_frozen_loader
    manifest_raw = exporter.optimizer.manifest_bytes(marker)
    context = {"run_id":"100","run_attempt":"1"}
    executable = positive.read_bytes()
    contract = _frozen_loader_contract(context,package,executable,manifest_raw,argv0_sha256=argv0_sha)
    invalid = run(positive,"--verify-assets","--verify-assets")
    assert proof.args[0] == invalid.args[0] == str(positive)
    observed = dict(contract,observations=[
        dict(args=result.args[1:],exit=result.returncode,stdout=_frozen_stream(result.stdout),
             stderr=_frozen_stream(result.stderr)) for result in (proof,invalid)])
    _verify_frozen_loader(observed,context,package,executable,manifest_raw)
    assert str(positive) not in json.dumps(observed)
    record = (b"NW05_RPT5_FROZEN_CPU_V1\0NW05_FROZEN_ASSETS_INVALID_ARGS\0"
              b"NW05_FROZEN_ASSETS=verified hardware:not_run package_sha256:"+raw_sha.encode()+b"\0")
    assert binary.count(record) == 1
    assert run(positive).returncode == 105  # only ordinary path reaches renderer tripwire
    for name,payload,link,diagnostic in (
        ("wrong-nwp",package[:-1],manifest,"NW05_FROZEN_PACKAGE_MISMATCH"),
        ("wrong-manifest",package,bytes(32),"NW05_LINK_MANIFEST_MISMATCH")):
        result = run(arm(name,payload,link),"--verify-assets")
        assert result.returncode == 70 and not result.stdout and result.stderr.splitlines() == [diagnostic.encode()]


def test_rpt5_frozen_static_requires_exact_manifest_build_and_linker_output(tmp_path, codec_dxc, monkeypatch):
    from pathlib import PureWindowsPath
    from test_nw06_raster_generated_groups import SOURCE
    from raster_subdivision_verify import _check_frozen_static, _frozen_static_identity, FROZEN_CONFIGURATION
    codec = compiler.compile_generated_shader
    monkeypatch.setattr(compiler,"compile_generated_shader",
                        lambda *args,**kwargs:dict(codec(*args,**kwargs),measured_dxc_version="1.8.2407.7"))
    result = exporter.export_graph(SOURCE,tmp_path/"frozen",_package_host_preview=True,
                                   dxc_executable="synthetic-codec-test")
    artifact = result.artifacts[nwp.COMMON_PROFILE_ID]
    package = artifact.package_bytes
    facts = deepcopy(artifact.manifest)
    facts["retained"]["dependencies"] = ["kernel32"]
    facts["dependencies_source"] = "specialized-pe-imports"
    exporter._refresh_manifest_sha256(facts)
    extent = (96,96)
    manifest = exporter.optimizer.manifest_bytes(facts)
    attached = bytes.fromhex(rs.sha(manifest))
    image, _, offset, _ = _rpt5_static_pe(attached)
    lock = bytearray(image)
    lock[offset+8:offset+16] = bytes(8)
    executable = exporter.embed_package(bytes(image),package,attached)
    cpp = exporter.generate_player_source(package_sha256=rs.sha(package),manifest_sha256=facts["manifest_sha256"],
        manifest=facts,memory_budget_bytes=exporter.DEFAULT_MEMORY_BUDGET,
        width=extent[0],height=extent[1],deferred_manifest_binding=True)
    checker = {"path":str(PureWindowsPath("C:/private/nw06_capability_check.exe")),"sha256":"8"*64}
    context = {"run_id":"100","run_attempt":"2","source_sha":"a"*40}
    cap = artifact.package.capability
    log = (json.dumps([checker["path"],str(PureWindowsPath("C:/owned/artifact/standalone.nwp"))])+"\r\n"+
           f"NW06_NATIVE_CAPABILITY_OK descriptors={cap.max_cbv_srv_uav_descriptors_per_frame} "
           f"root_dwords={cap.max_root_signature_dword_cost}\r\n").encode()
    receipt = _frozen_static_identity(context,FROZEN_CONFIGURATION,rs.sha(cpp.encode()),rs.sha(bytes(lock)),
                                      package,executable,manifest,checker,log)
    assert _check_frozen_static(receipt,context,package,executable,manifest,checker,log,extent=extent)["native_exe_loader"] == "not-run"
    generic, *_ = _rpt5_static_pe(manifest)
    ordinary = exporter.embed_package(bytes(generic),package,manifest)
    with pytest.raises(ValueError,match="digest-bound companion"):
        _check_frozen_static({**receipt,"pe_sha256":rs.sha(ordinary)},context,package,ordinary,manifest,checker,log,extent=extent)
    donor = bytearray(image)
    donor[512] ^= 1
    substituted = exporter.embed_package(bytes(donor),package,attached)
    with pytest.raises(ValueError,match="original linker image"):
        _check_frozen_static({**receipt,"pe_sha256":rs.sha(substituted)},context,package,substituted,manifest,checker,log,extent=extent)
    with pytest.raises(ValueError,match="frozen singleton build configuration"):
        _check_frozen_static({**receipt,"configuration":{**FROZEN_CONFIGURATION,"NW05_FROZEN_EMBEDDED_SPECIALIZATION":"OFF"}},
                             context,package,executable,manifest,checker,log,extent=extent)
    fake_log = log.replace(b".nwp",b".exe")
    with pytest.raises(ValueError,match="external package checker"):
        _check_frozen_static({**receipt,"checker_log_sha256":rs.sha(fake_log)},context,
                             package,executable,manifest,checker,fake_log,extent=extent)


def test_rpt5_frozen_loader_receipt_requires_same_typed_binary_and_both_outcomes():
    from raster_subdivision_verify import _frozen_loader_contract, _frozen_stream, _verify_frozen_loader
    package = b"frozen receipt control"
    context = {"run_id":"112","run_attempt":"1"}
    argv0_sha = "c"*64
    manifest = exporter.optimizer.manifest_bytes({"rpt5_frozen_asset_verification":exporter.FROZEN_RPT5_ASSET_VERIFICATION})
    companion = bytes.fromhex(rs.sha(manifest))
    image,*_ = _rpt5_static_pe(companion)
    record = bytes(1).join(text.encode("ascii") for text in exporter.frozen_rpt5_asset_record(rs.sha(package)))+bytes(1)
    image[1200:1200+len(record)] = record
    executable = exporter.embed_package(bytes(image),package,companion)
    contract = _frozen_loader_contract(context,package,executable,manifest,argv0_sha256=argv0_sha)
    def stream(lines, delim):
        return _frozen_stream(b"".join(line.encode("ascii")+delim for line in lines))
    def receipt(delim):
        return dict(contract,observations=[dict(row,stdout=stream(row["stdout"],delim),
                                                stderr=stream(row["stderr"],delim)) for row in contract["observations"]])
    for ending in (b"\n",b"\r\n"):
        _verify_frozen_loader(receipt(ending),context,package,executable,manifest)
    for mutate in (
        lambda row:row["observations"].pop(),
        lambda row:row["observations"][0]["args"].append("alternate.nwp"),
        lambda row:row["observations"][1].update(exit=0),
        lambda row:row["observations"][0].update(stdout=_frozen_stream(b"")),
        lambda row:row["argv0"].update(canonical_path_sha256="b"*64),
        lambda row:row["identity"].update(run_attempt="2")):
        bad = deepcopy(receipt(b"\r\n"))
        mutate(bad)
        with pytest.raises(ValueError,match="frozen launcher result"):
            _verify_frozen_loader(bad,context,package,executable,manifest)

    bad = receipt(b"\r\n")
    bad["observations"][0]["stdout"]["sha256"] = "b"*64
    with pytest.raises(ValueError,match="original stream bytes"):
        _verify_frozen_loader(bad,context,package,executable,manifest)

    expected_stdout = contract["observations"][0]["stdout"]
    bad = receipt(b"\r\n")
    bad["observations"][0]["stdout"] = _frozen_stream(expected_stdout[0].encode()+b"\n"+
        b"".join(line.encode()+b"\r\n" for line in expected_stdout[1:]))
    with pytest.raises(ValueError,match="stream line endings"):
        _verify_frozen_loader(bad,context,package,executable,manifest)
    for changed in (bytes(image)+record,
                    bytes(image).replace(b"NW05_FROZEN_ASSETS_INVALID_ARGS\0",b"NW05_FROZEN_ASSETS_INVALID_ARGS\n\0"),
                    bytes(image)+b"NW05_FROZEN_ASSETS_INVALID_ARGS\0"):
        with pytest.raises(ValueError,match="unique exact typed frozen CPU record"):
            _frozen_loader_contract(context,package,exporter.embed_package(changed,package,companion),manifest,
                                    argv0_sha256=argv0_sha)
    image[1200] = 0
    with pytest.raises(ValueError,match="linked image lacks"):
        _frozen_loader_contract(context,package,exporter.embed_package(bytes(image),package,companion),manifest,
                                argv0_sha256=argv0_sha)


def test_rpt5_standalone_receipt_reopens_ordinary_package_and_companion(tmp_path, codec_dxc, monkeypatch):
    import time
    from raster_subdivision_verify import ROLE, receive_ordinary_zip, stage_ordinary_zip, verify_standalone
    from nwp_raster_grouped import STENCIL_ENTRY, STENCIL_TYPE
    from nwp_raster_mesh_topology import ENTRY as TOPOLOGY_ENTRY, TYPE as TOPOLOGY
    from raster_shader_verify import RasterShaderReplay
    from test_nw06_raster_generated_groups import SOURCE

    codec = compiler.compile_generated_shader
    monkeypatch.setattr(compiler,"compile_generated_shader",
                        lambda *args,**kwargs: dict(codec(*args,**kwargs),measured_dxc_version="1.8.2407.7"))
    result = exporter.export_graph(SOURCE, tmp_path / "standalone", _package_host_preview=True,
                                   dxc_executable="synthetic-codec-test")
    artifact = result.artifacts[nwp.COMMON_PROFILE_ID]
    raw = artifact.package_bytes
    manifest = exporter.optimizer.manifest_bytes(artifact.manifest)
    workload, = (s for s in artifact.package.shaders if s.entry_point == STENCIL_ENTRY)
    topology, = (s for s in artifact.package.shaders if s.entry_point == TOPOLOGY_ENTRY)
    seen = []

    def fixture_verify(self, *, hlsl, slot, actual_dxil, stencil_count=None, mesh_shape=None, **kwargs):
        if kwargs["entry_point"] == STENCIL_ENTRY:
            assert stencil_count == 1026 and mesh_shape is None
        else:
            assert kwargs["entry_point"] == TOPOLOGY_ENTRY and mesh_shape in (
                (7,1026,1184,6144,0), (1,1922,2136,11520,1))
        seen.append((slot,actual_dxil))
        self.tooling.checked_slots += 1
        self.tooling.compile_count += 1
        return dict(windows_dxil_sha256=rs.sha(actual_dxil),linux_dxil_sha256=rs.sha(actual_dxil),
                    canonical_ir_sha256=rs.sha(hlsl.encode()))

    monkeypatch.setattr(RasterShaderReplay,"verify",fixture_verify)
    image = exporter.embed_package(b"MZ fixture only",raw,manifest)
    with pytest.raises(ValueError,match="sealed PE closure"):
        verify_standalone(SOURCE,raw,image,manifest,binding={"input":"fixture only"})
    assert not seen
    import raster_subdivision_verify
    with monkeypatch.context() as mixed:
        mixed.setattr(raster_subdivision_verify,"_verify_standalone_pe",lambda *args:None)
        envelope = verify_standalone(SOURCE,raw,image,manifest,binding={"input":"fixture only"})
    assert envelope["format"] == "nodewerk.standalone-raster-replays" and envelope["roles"].keys() == {ROLE,TOPOLOGY}
    for proof in envelope["roles"].values():
        assert proof["mode"] == "standalone" and proof["binding"]["pe_sha256"] == rs.sha(image)
    assert seen == [(workload.shader_id,workload.blob),(topology.shader_id,topology.blob)]
    with pytest.raises(ValueError,match="does not bind"):
        verify_standalone(SOURCE,raw,image,manifest+b" ",binding={"input":"fixture only"})

    # Mock the native build with an unbound structural PE. The ordinary
    # exporter still discovers imports, seals the manifest and emits its
    # own profile-named files. The receiver checks the sealed PE itself.
    from zipfile import ZipFile
    template = tmp_path / "template.exe"
    unbound, _, offset, _ = _rpt5_static_pe(b"")
    unbound[offset+8:offset+16] = bytes(8)
    template.write_bytes(unbound)
    monkeypatch.setattr(exporter,"_build_specialized_player",lambda path,*args,**kwargs: path.read_bytes())
    source = _rpt5_topology_only_source(tmp_path / "standalone-zero.nwgraph")
    authored = source.read_bytes()
    exported = tmp_path / "standalone-zero-export"
    result = exporter.export_graph(source,exported,settings=exporter.ExportSettings(player_template=str(template)),
                                   dxc_executable="synthetic-codec-test")
    zero = result.artifacts[nwp.COMMON_PROFILE_ID]
    assert not any(p.type == STENCIL_TYPE for p in zero.package.parameters)
    slot, = (s for s in zero.package.shaders if s.entry_point == TOPOLOGY_ENTRY)
    manifest = exporter.optimizer.manifest_bytes(zero.manifest)
    zipped = tmp_path / "ordinary-standalone.zip"
    end = time.monotonic() + 30
    stage_ordinary_zip(source,exported,zipped,source_sha256=rs.sha(authored),expires=end)
    expected = {"source.nwgraph":authored,"standalone.nwp":zero.package_bytes,
                "standalone.exe":zero.executable_bytes,"link-manifest.json":manifest}
    with ZipFile(zipped) as archive:
        assert len(archive.infolist()) == 4 and {k:archive.read(k) for k in archive.namelist()} == expected
    raw_archive = zipped.read_bytes()
    identity = {"repository":"Bateriusz/nodewerk","source":"a"*40,"tree":"b"*40,"run":"155","attempt":"1",
                "source_sha256":rs.sha(authored),
                "artifact":{"id":"321","size":len(raw_archive),"sha256":rs.sha(raw_archive)}}
    seen.clear()
    verified = receive_ordinary_zip(zipped,identity,expires=end)
    assert list(verified["roles"]) == [TOPOLOGY] and seen == [(slot.shader_id,slot.blob)]
    proof = verified["roles"][TOPOLOGY]
    assert proof["mode"] == "standalone" and proof["binding"]["artifact"] == identity["artifact"]
    assert proof["binding"]["source_sha256"] == identity["source_sha256"]
    assert proof["records"][0]["normal_mode"] == 1
    with pytest.raises(ValueError,match="source differs from authenticated Git"):
        receive_ordinary_zip(zipped,dict(identity,source_sha256="0"*64))
    with pytest.raises(ValueError,match="archive differs from authenticated original"):
        receive_ordinary_zip(zipped,dict(identity,artifact={**identity["artifact"],"sha256":"0"*64}))
    # A missing player or an intact package from the mixed export cannot be
    # staged. Neither failure may publish a partial ZIP or overwrite evidence.
    rejected = tmp_path / "rejected.zip"
    with pytest.raises(FileExistsError):
        stage_ordinary_zip(source,exported,zipped,source_sha256=rs.sha(authored),expires=end)
    with pytest.raises(ValueError,match="deadline expired"):
        stage_ordinary_zip(source,exported,rejected,source_sha256=rs.sha(authored),expires=0)
    with pytest.raises(ValueError,match="source differs from authenticated Git"):
        stage_ordinary_zip(source,exported,rejected,source_sha256="0"*64,expires=end)
    player = exported / zero.executable_name
    player.unlink()
    with pytest.raises(ValueError,match="missing or linked ordinary export member standalone.exe"):
        stage_ordinary_zip(source,exported,rejected,source_sha256=rs.sha(authored),expires=end)
    player.write_bytes(zero.executable_bytes)
    player.with_suffix(".nwp").write_bytes(raw)
    with pytest.raises(ValueError,match="does not bind package and manifest"):
        stage_ordinary_zip(source,exported,rejected,source_sha256=rs.sha(authored),expires=end)
    assert not rejected.exists() and zipped.read_bytes() == raw_archive

    # Authenticate each altered archive independently so the receiver must
    # reject the actual roster and binding, even with a matching ZIP digest.
    missing = dict(expected)
    del missing["standalone.exe"]
    for members,reason in ((missing,"member roster"),({**expected,"standalone.exe":image},"does not bind")):
        with ZipFile(rejected,"w") as archive:
            for name,data in members.items():
                archive.writestr(name,data)
        damaged = rejected.read_bytes()
        authority = dict(identity,artifact={"id":"322","size":len(damaged),"sha256":rs.sha(damaged)})
        with pytest.raises(ValueError,match=reason):
            receive_ordinary_zip(rejected,authority,expires=end)
    assert seen == [(slot.shader_id,slot.blob)]
