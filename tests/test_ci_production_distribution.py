"""Portable shipping contracts; synthetic PE/DXIL are codec fixtures only.

Real Windows linking, the hosted event and downloads require separate workflow
observation. These tests never claim native execution.
"""
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
import shutil
import sys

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
from test_nw03_compiler_fixture import make_dxil_container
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


@pytest.mark.parametrize("identifier", [t["id"] for t in shipping.catalog(ROOT, "HEAD") if t["kind"] == "native"])
@pytest.mark.parametrize("profile", shipping.PROFILES, ids=lambda p: p["name"])
def test_native_projection_preserves_authored_content_and_score(plan, tmp_path, identifier, profile):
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


@pytest.fixture
def codec_dxc(monkeypatch):
    """Use explicit synthetic compiler bytes for portable lowering tests only."""
    raw = make_dxil_container()
    real_validation = compiler.validate_dxil_container
    def validation(data, **_):
        result = real_validation(data, allow_test_container=True)
        return {**result, "is_test_container": False}
    monkeypatch.setattr(compiler, "validate_dxil_container", validation)
    monkeypatch.setattr(compiler, "resolve_dxc", lambda *_: "synthetic-codec-test")
    monkeypatch.setattr(compiler, "query_dxc_version", lambda *_: compiler.load_pinned_dxc_version(ROOT) + ".7")
    def compile_fixture(shader, destination, **_):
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


@pytest.mark.parametrize("identifier", ["nw14.hotel_corridor.native", "nw15.latchkey"])
@pytest.mark.parametrize("profile", shipping.PROFILES[1:], ids=lambda p: p["name"])
def test_independent_native_relowering_rejects_resealed_scene_and_extent(plan, tmp_path, codec_dxc, identifier, profile):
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


def film_fixture(tmp_path, codec_dxc, plan):
    """A short source-complete film exercises the real ordinary exporter/decoder."""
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
    shutil.rmtree(out)
    shutil.copytree(pristine, out)
    receipt = shipping.object_json((out / shipping.RECEIPT).read_bytes())
    receipt["attempt"] = "1"
    (out / shipping.RECEIPT).write_bytes(shipping.encode(receipt))
    with pytest.raises(ValueError, match="run/attempt"):
        shipping.verify(plan, target["id"], out)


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
    def run(command, **kwargs):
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
