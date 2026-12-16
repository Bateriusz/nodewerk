"""Offline qualification receipt tests; all PE/DXIL here are explicit fixtures."""
from copy import deepcopy
from pathlib import Path

import pytest

from test_ci_production_distribution import ROOT, codec_dxc, event, exporter, nwp, shipping
from test_dependency_closure_and_accounting import build_synthetic_pe64
import native_uhd_smoke as smoke
from ci import release_inputs


@pytest.mark.parametrize("reader", [None, "OFF"], ids=["missing", "disabled"])
def test_shared_shipping_template_requires_native_uhd_reader(tmp_path, reader):
    entries = dict(release_inputs.EXPECTED)
    if reader is None:
        entries.pop("NW13_NATIVE_UHD_READER")
    else:
        entries["NW13_NATIVE_UHD_READER"] = reader
    (tmp_path / "CMakeCache.txt").write_text(
        "".join(f"{key}:BOOL={value}\n" for key, value in entries.items()), encoding="utf-8")
    with pytest.raises(ValueError, match="configuration mismatch: NW13_NATIVE_UHD_READER"):
        release_inputs.configuration(tmp_path)


@pytest.fixture
def context(event, monkeypatch):
    monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request")
    monkeypatch.setenv("GITHUB_REF", "refs/pull/172/merge")
    return smoke.request(event["GITHUB_SHA"])


@pytest.mark.parametrize("key,value", [
    ("GITHUB_EVENT_NAME", "push"), ("GITHUB_REF", "refs/heads/main"),
    ("GITHUB_SHA", "0" * 40), ("GITHUB_RUN_ATTEMPT", "0"),
    ("GITHUB_REPOSITORY", "../foreign"),
])
def test_qualification_has_its_own_exact_event_identity(context, monkeypatch, key, value):
    monkeypatch.setenv(key, value)
    with pytest.raises(ValueError):
        smoke.request(context["source"])


def test_qualification_does_not_change_production_event_admission(context):
    assert context["role"] != shipping.ROLE
    assert [target["id"] for target in context["targets"]] == list(smoke.CASES)
    with pytest.raises(ValueError, match="main push"):
        shipping.make_plan()


def test_cross_host_inventory_uses_ordinal_relative_names(tmp_path, monkeypatch):
    names = ("README.md", "UHD/common/common.nwp", "evidence/check.exe", "source/input.nwgraph")
    for name in names:
        shipping.write_new(tmp_path, name, name.encode())
    expected = shipping.inventory(tmp_path)
    class CasefoldPath(type(tmp_path)):
        def __lt__(self, other):
            return self.as_posix().casefold() < other.as_posix().casefold()
    # Exercise the actual inventory with Windows comparison behavior even on
    # the independent Linux verifier, without changing file reads or hashes.
    monkeypatch.setattr(shipping, "ordinary_root", lambda _: CasefoldPath(tmp_path))
    windows = shipping.inventory(tmp_path)
    assert list(windows) == list(expected) == sorted(names)
    assert "".join(h + "  " + p + "\n" for p,h in windows.items()) == "".join(
        h + "  " + p + "\n" for p,h in expected.items())


@pytest.mark.parametrize("alternate_layout", [False, True], ids=("history", "stateless"))
def test_owned_scratch_alias_is_canonical_before_actual_retention(tmp_path, alternate_layout):
    from nw13_physical_inspection import retain_arm_members
    # Exercise the actual retained-member helper and both export layouts.
    # The payload only tests path/PE-trailer binding; other tests prove NWP.
    real = tmp_path / "owned"
    real.mkdir()
    alias = real / ".." / "owned"
    package, manifest = b"explicit package-path fixture", b"{}"
    image = exporter.embed_package(build_synthetic_pe64(["kernel32.dll"]), package, manifest)
    (real / shipping.members.PLAYER).write_bytes(image)
    stem = shipping.members.PLAYER.removesuffix(".exe")
    (real / (stem + ".nwp" if alternate_layout else "common.nwp")).write_bytes(package)
    (real / (stem + ".manifest.json" if alternate_layout else "link-manifest.json")).write_bytes(manifest)
    measured = {"executable_sha256": shipping.rs.sha(image), "package_sha256": shipping.rs.sha(package),
                "manifest_file_sha256": shipping.rs.sha(manifest)}
    assert (alias / shipping.members.PLAYER).is_file()
    assert not (alias / shipping.members.PLAYER).is_symlink()
    with pytest.raises(ValueError, match="not an ordinary immutable bundle member"):
        retain_arm_members(alias, measured)
    canonical = shipping.owned_scratch_root(alias)
    assert canonical == real.resolve()
    retain_arm_members(canonical, measured)
    assert (canonical / "common.nwp").read_bytes() == package
    assert (canonical / "link-manifest.json").read_bytes() == manifest
    # Resolving an owned TemporaryDirectory is not permission to normalize
    # received archive roots or to accept mutated retained members.
    with pytest.raises(ValueError, match="missing or linked"):
        shipping.ordinary_root(alias)
    (canonical / "common.nwp").write_bytes(b"changed")
    with pytest.raises(ValueError, match="differs from its embedded"):
        retain_arm_members(canonical, measured)


def test_checkout_proof_accepts_git_eol_normalization_but_rejects_changes(tmp_path):
    shipping.git(tmp_path, "init", "-q")
    shipping.git(tmp_path, "config", "core.autocrlf", "false")
    source = tmp_path / "README.md"
    source.write_bytes(b"Exact source\nSecond line\n")
    shipping.git(tmp_path, "add", "--", "README.md")
    oid = shipping.git(tmp_path, "rev-parse", ":README.md").decode().strip()
    targets = [{"inputs": {"README.md": {"blob": oid}}}]
    shipping.git(tmp_path, "config", "core.autocrlf", "true")
    source.unlink()
    shipping.git(tmp_path, "checkout-index", "--force", "--", "README.md")
    assert source.read_bytes() == b"Exact source\r\nSecond line\r\n"
    shipping.verify_checkout_sources(tmp_path, targets)
    source.write_bytes(b"Different source\r\nSecond line\r\n")
    with pytest.raises(ValueError, match="Git blob"):
        shipping.verify_checkout_sources(tmp_path, targets)


@pytest.mark.parametrize("version,accepted", [
    ("1.8.2407", True), ("1.8.2407.7", True), ("1.8.24070", False),
    ("foreign-1.8.2407", False), ("1.8.2407.7.8", False), ("1.8.2500", False),
])
def test_measured_windows_dxc_identity_preserves_build_suffix(version, accepted):
    from dataclasses import replace
    capability = replace(nwp.CapabilityRecord(), toolchain_dxc_version=version, toolchain_identity="dxc:" + version)
    if accepted:
        assert shipping.pinned_dxc_version(capability) == version
    else:
        with pytest.raises(ValueError, match="unpinned"):
            shipping.pinned_dxc_version(capability)


def reseal(root, receipt):
    (root / "SHA256.txt").unlink(missing_ok=True)
    files = shipping.inventory(root, excluded=(smoke.RECEIPT,))
    shipping.write_new(root, "SHA256.txt", "".join(h + "  " + p + "\n" for p,h in files.items()).encode())
    receipt["files"] = shipping.inventory(root, excluded=(smoke.RECEIPT,))
    (root / smoke.RECEIPT).write_bytes(shipping.encode(receipt))
    return shipping.members.sha(root / smoke.RECEIPT)


@pytest.fixture
def delivery(context, tmp_path, codec_dxc, monkeypatch):
    out = tmp_path / "delivery"
    out.mkdir()
    image = build_synthetic_pe64(["kernel32.dll", "d3d12.dll"],
                                 rdata_tail=exporter.MANIFEST_BINDING_PLACEHOLDER)
    template = tmp_path / "synthetic-link-boundary.exe"
    template.write_bytes(image)
    monkeypatch.setattr(exporter, "_build_specialized_player", lambda *_, **__: image)
    shipping.write_new(out, smoke.CHECKER, image)
    rows = {}
    for target in context["targets"]:
        staged = out / "targets" / target["id"]
        staged.mkdir(parents=True)
        shipping.stage_sources(ROOT, target, staged)
        definition, original, _ = shipping.native_source(ROOT, context, target)
        if target["graph_authority"] == "derived-from-tracked-json":
            shipping.write_new(staged, "source/" + definition["graph"], original)
        work = tmp_path / target["id"]
        work.mkdir()
        graph, audio, projection = shipping.project_native(ROOT, context, target, smoke.PROFILE, work)
        shipping.write_new(staged, "UHD/projected.nwgraph", graph.read_bytes())
        result = exporter.export_graph(graph, work / "ordinary-export",
            settings=exporter.ExportSettings(byte_ceiling=None, player_template=str(template)),
            dxc_executable="synthetic-codec-test", audio_song_payload=audio)
        artifact = result.artifacts[nwp.COMMON_PROFILE_ID]
        manifest_raw = (work / "ordinary-export/link-manifest.json").read_bytes()
        for name, raw in (("nodewerk-player.exe", artifact.executable_bytes), ("common.nwp", artifact.package_bytes),
                          ("link-manifest.json", manifest_raw)):
            shipping.write_new(staged, "UHD/common/" + name, raw)
        # This fixture proves archive and semantic binding; it makes no native
        # benchmark/control-link claim about its synthetic PE template.
        content = {"executable_sha256": shipping.rs.sha(artifact.executable_bytes),
            "package_sha256": shipping.rs.sha(artifact.package_bytes),
            "manifest_file_sha256": shipping.rs.sha(manifest_raw), "audio_song_sha256": shipping.rs.sha(audio),
            "manifest_sha256": artifact.manifest["manifest_sha256"]}
        rows[target["id"]] = {"profile": {"projection": projection, "arms": {"common": {
            "directory": "UHD/common", "independent_build": "UHD/common", "content": content,
            "inbox_imports": shipping.pe_imports(staged / "UHD/common/nodewerk-player.exe")}}},
            "native_decoder": {"exit_code": 0, "stdout": smoke.checker_output(artifact.package), "stderr": ""}}
    tools = {name: "1" * 64 for name in ("CMAKE_TOOLCHAIN_FILE", "CMAKE_CXX_COMPILER", "CMAKE_LINKER",
                                         "NW_DXC_EXECUTABLE", "CMAKE_MAKE_PROGRAM")}
    tools["CMAKE_TOOLCHAIN_FILE"] = shipping.rs.sha(shipping.git(ROOT, "show", context["source"] + ":cmake/toolchains/msvc-x64.cmake"))
    receipt = {**context, "state": "unqualified-build-input", "scope": smoke.SCOPE,
        "build_facts": {"effective": {**release_inputs.EXPECTED, "NW_BUILD_AUDIO": "OFF"}, "tools": tools},
        "checker_sha256": shipping.members.sha(out / smoke.CHECKER), "cases": rows}
    shipping.write_new(out, "README.md", smoke.guide(context))
    digest = reseal(out, receipt)
    return out, receipt, digest


def test_independent_smoke_reopens_both_ordinary_exported_packages(delivery, context, monkeypatch):
    root, receipt, digest = delivery
    def forbidden(*_, **__):
        raise AssertionError("independent verifier executed a delivered process")
    # Canonical source helper may legitimately run from the checked-out repo;
    # assert instead that no package/executable path from the archive runs.
    actual_run = shipping.subprocess.run
    def watched(args, *rest, **kwargs):
        if isinstance(args, (list, tuple)) and args and str(root) in str(args[0]):
            forbidden()
        return actual_run(args, *rest, **kwargs)
    monkeypatch.setattr(shipping.subprocess, "run", watched)
    result = smoke.verify(context["source"], root, digest)
    assert result["status"] == "offline-verified" and result["cases"] == list(smoke.CASES)
    assert set(receipt["files"]) == smoke.expected_files(context, ROOT)


@pytest.mark.parametrize("mutation", [
    lambda r: r.update(attempt="7"),
    lambda r: r.update(role=shipping.ROLE),
    lambda r: r["cases"].pop(smoke.CASES[0]),
    lambda r: r["cases"][smoke.CASES[0]]["native_decoder"].update(exit_code=1),
    lambda r: r["build_facts"]["effective"].update(NW_BUILD_AUDIO="ON"),
    lambda r: r["cases"][smoke.CASES[1]]["profile"]["projection"].update(extent=[1920,1080]),
])
def test_resealed_qualification_cannot_change_semantics(delivery, context, mutation):
    root, receipt, _ = delivery
    changed = deepcopy(receipt)
    mutation(changed)
    digest = reseal(root, changed)
    with pytest.raises(ValueError):
        smoke.verify(context["source"], root, digest)


def test_qualification_checks_external_digest_and_exact_members(delivery, context):
    root, receipt, digest = delivery
    with pytest.raises(ValueError, match="independent job output"):
        smoke.verify(context["source"], root, "0" * 64)
    shipping.write_new(root, "targets/foreign.exe", b"extra")
    digest = reseal(root, receipt)
    with pytest.raises(ValueError, match="additional"):
        smoke.verify(context["source"], root, digest)


def test_qualification_rejects_resealed_memory_ceiling(delivery, context):
    root, receipt, _ = delivery
    target = smoke.CASES[0]
    directory = root / "targets" / target / "UHD/common"
    manifest_path = directory / "link-manifest.json"
    manifest = shipping.object_json(manifest_path.read_bytes())
    manifest["link_metadata"]["memory_budget_bytes"] = 512 * 1024**2
    exporter._refresh_manifest_sha256(manifest)
    raw = exporter.optimizer.manifest_bytes(manifest)
    manifest_path.write_bytes(raw)
    from nw11_production_binding import embedded_payloads
    image_path = directory / "nodewerk-player.exe"
    pe, package, _ = embedded_payloads(image_path.read_bytes())
    image_path.write_bytes(exporter.embed_package(pe, package, raw))
    digest = reseal(root, receipt)
    with pytest.raises(ValueError, match="memory ceiling"):
        smoke.verify(context["source"], root, digest)


def test_neutral_uhd_source_and_independent_artifact_contract(tmp_path, codec_dxc, monkeypatch):
    from ci import engine_film as engine
    monkeypatch.chdir(tmp_path)
    graph, song = engine.stage(Path("relative/input"),
                               *nwp.NATIVE_UHD_EXTENT, native_uhd=True)
    assert graph.is_absolute() and graph.parent == tmp_path / "relative/input"
    assert song.is_file()
    # Do not let absolute-path normalization follow a linked parent. On
    # Windows a runner without symlink privileges may deny creating the link;
    # the portable Linux owner exercises the real filesystem negative.
    import os
    target = tmp_path / "link-target"
    target.mkdir()
    alias = tmp_path / "linked-parent"
    try:
        alias.symlink_to(target, target_is_directory=True)
    except OSError as exc:
        if os.name != "nt" or getattr(exc, "winerror", None) != 1314:
            raise
    else:
        with pytest.raises(ValueError, match="missing or linked production directory"):
            engine.stage(Path("linked-parent/forbidden"), 64, 48)
        assert not (target / "forbidden").exists()
    audio = exporter.read_audio_song(str(song), film_document=exporter.nw03.load_graph(graph))
    image = build_synthetic_pe64(["kernel32.dll", "d3d12.dll"],
                                 rdata_tail=exporter.MANIFEST_BINDING_PLACEHOLDER)
    template = tmp_path / "template.exe"
    template.write_bytes(image)
    monkeypatch.setattr(exporter, "_build_specialized_player", lambda *_, **__: image)
    result = exporter.export_graph(graph, tmp_path / "export",
        settings=exporter.ExportSettings(byte_ceiling=None, player_template=str(template)),
        dxc_executable="synthetic-codec-test", audio_song_payload=audio)
    artifact = result.artifacts[nwp.COMMON_PROFILE_ID]
    raw = (tmp_path / "export" / engine.MANIFEST).read_bytes()
    model, score = engine.package_contract(graph, song, artifact.executable_bytes,
        artifact.package_bytes, raw, extent=nwp.NATIVE_UHD_EXTENT)
    assert score == audio
    shipping._reassemble_native(graph, audio, model, tmp_path)
    bad = deepcopy(artifact.manifest)
    bad["link_metadata"]["memory_budget_bytes"] = 512 * 1024**2
    exporter._refresh_manifest_sha256(bad)
    wrong = exporter.optimizer.manifest_bytes(bad)
    with pytest.raises(ValueError, match="standalone player differs"):
        engine.package_contract(graph, song, artifact.executable_bytes, artifact.package_bytes,
            wrong, extent=nwp.NATIVE_UHD_EXTENT)
    from nw11_production_binding import embedded_payloads
    pe, package, _ = embedded_payloads(artifact.executable_bytes)
    with pytest.raises(ValueError, match="memory ceiling"):
        engine.package_contract(graph, song, exporter.embed_package(pe, package, wrong), package,
            wrong, extent=nwp.NATIVE_UHD_EXTENT)



def test_neutral_reconstruction_source_schedule_and_adapter_contract(tmp_path, codec_dxc, monkeypatch):
    from dataclasses import replace
    import json
    from ci import engine_film as engine
    import nw08_editor

    graph, song = engine.stage(tmp_path / "source", 1920, 1080)
    document = exporter.nw03.load_graph(graph)
    audio = exporter.read_audio_song(str(song), film_document=document)
    image = build_synthetic_pe64(["kernel32.dll", "d3d12.dll"],
                                 rdata_tail=exporter.MANIFEST_BINDING_PLACEHOLDER)
    template = tmp_path / "template.exe"
    template.write_bytes(image)
    monkeypatch.setattr(exporter, "_build_specialized_player", lambda *_, **__: image)
    original_compile = exporter.nw03.compile_generated_shader

    def fixture_compile(*args, **kwargs):
        return {**original_compile(*args, **kwargs),
                "measured_dxc_version": exporter.nw03.query_dxc_version("synthetic-codec-test")}

    monkeypatch.setattr(exporter.nw03, "compile_generated_shader", fixture_compile)
    models = {}
    for mode in engine.MODES:
        artifact = exporter.export_graph(graph, tmp_path / mode,
            settings=exporter.ExportSettings(byte_ceiling=None, player_template=str(template),
                reconstruction_mode=mode, streamline_include_dir=str(tmp_path) if mode != "native" else ""),
            dxc_executable="synthetic-codec-test", audio_song_payload=audio).artifacts[nwp.COMMON_PROFILE_ID]
        model = nwp.decode_package(artifact.package_bytes, allow_dev=False)
        engine.reconstruction_program(graph, audio, model, artifact.manifest, mode, tmp_path)
        models[mode] = (model, artifact.manifest)

    # A correctly lowered, internally coherent foreign source program cannot
    # substitute for the selected neutral graph, even with its own metadata.
    doc = exporter.nw03.load_graph(graph)
    root, = exporter.nw03._reachable_shader_roots(doc)
    scene = json.loads(root.params["scene"][0])
    scene["materials"][0]["emission"] = [0, 0, 1]
    root.params["scene"] = [json.dumps(scene)]
    foreign = tmp_path / "foreign.nwgraph"
    foreign.write_text(nw08_editor.emit_graph_text(doc), encoding="utf-8")
    actual = exporter.export_graph(foreign, tmp_path / "foreign",
        settings=exporter.ExportSettings(byte_ceiling=None, player_template=str(template)),
        dxc_executable="synthetic-codec-test", audio_song_payload=audio).artifacts[nwp.COMMON_PROFILE_ID]
    with pytest.raises(ValueError, match="independent lowering"):
        engine.reconstruction_program(graph, audio, nwp.decode_package(actual.package_bytes),
                                      actual.manifest, "native", tmp_path)

    model, manifest = models["native"]
    schedule = list(model.frame)
    i = next(i for i, ins in enumerate(schedule) if ins.opcode == "frame.dispatch")
    op = schedule[i].operands[0]
    schedule[i] = replace(schedule[i], operands=(replace(op, value=op.value + 1), *schedule[i].operands[1:]))
    with pytest.raises(ValueError):
        engine.reconstruction_program(graph, audio, replace(model, frame=schedule), manifest, "native", tmp_path)
    bad = deepcopy(manifest)
    bad["shaders"][0]["specialization_id"] = "foreign-role"
    with pytest.raises(ValueError, match="shader source/role"):
        engine.reconstruction_program(graph, audio, model, bad, "native", tmp_path)
    bad = deepcopy(manifest)
    bad["audio"]["presentation_cues"] = {"cues": [{"cue_id": "foreign"}]}
    with pytest.raises(ValueError, match="cue binding"):
        engine.reconstruction_program(graph, audio, model, bad, "native", tmp_path)

    raw = nwp.encode_package(model)
    stats = {"package_sha256": engine.sha(raw), "width": 1920, "height": 1080,
             "frames_rendered": 1, "frames_presented": 0, "session_renders": 1, "fence_retired": True,
             "adapter_identity_queried": True, "adapter_is_software": True,
             "adapter_vendor_id": 0x1414, "adapter_device_id": 0x8c,
             "adapter_luid_low": 1, "adapter_luid_high": 0,
             "frame_instructions": [ins.opcode for ins in model.frame]}
    assert engine.common_capture_contract(stats, raw, (1920, 1080))["adapter_is_software"]
    for key, value in (("adapter_identity_queried", False), ("frame_instructions", []),
                       ("fence_retired", False), ("package_sha256", "0" * 64)):
        with pytest.raises(ValueError, match="adapter/schedule"):
            engine.common_capture_contract({**stats, key: value}, raw, (1920, 1080))


def test_explicit_neutral_uhd_two_arm_verdict_and_negative_controls(tmp_path, codec_dxc, monkeypatch):
    """Both real source lowerings; only the Windows DXC/link/CPU boundary is replaced."""
    from dataclasses import replace
    import json
    import sys

    from ci import engine_film as engine

    source = shipping.git(ROOT, "rev-parse", "HEAD").decode().strip()
    tree = shipping.git(ROOT, "rev-parse", "HEAD^{tree}").decode().strip()
    for key, value in {
        "GITHUB_SHA": source, "GITHUB_REPOSITORY": "Bateriusz/nodewerk",
        "GITHUB_RUN_ID": "513", "GITHUB_RUN_ATTEMPT": "3",
        "PLAN": json.dumps({"revision": source, "tree": tree, "id": "pinned-fixture-plan",
                            "delivery": "none", "hosted_render_policy": "bounded-v1"}),
    }.items():
        monkeypatch.setenv(key, value)
    out = tmp_path / "receipt-input"
    out.mkdir()
    checker = out / engine.CHECKER
    image = build_synthetic_pe64(["kernel32.dll", "d3d12.dll"],
                                 rdata_tail=exporter.MANIFEST_BINDING_PLACEHOLDER)
    template = tmp_path / "synthetic-template.exe"
    template.write_bytes(image)
    monkeypatch.setattr(exporter, "_build_specialized_player", lambda *_, **__: image)
    shipping.write_new(out, engine.CHECKER, image)
    rows, models = {}, {}
    for role in engine.UHD_ARMS:
        sampled = role == "sampled-history"
        graph, song = engine.stage(out / role, *nwp.NATIVE_UHD_EXTENT, native_uhd=True,
                                   sampled_uhd=sampled)
        audio = exporter.read_audio_song(str(song), film_document=exporter.nw03.load_graph(graph))
        result = engine.measurement._export(
            graph, tmp_path / role / "export", tmp_path / role / "build", template, "synthetic-codec-test", audio,
            revision=source)
        artifact = result.artifacts[nwp.COMMON_PROFILE_ID]
        for name, value in ((engine.PLAYER, artifact.executable_bytes), (engine.PACKAGE, artifact.package_bytes),
                            (engine.MANIFEST, exporter.optimizer.manifest_bytes(artifact.manifest))):
            shipping.write_new(graph.parent, name, value)
        models[role] = nwp.decode_package(artifact.package_bytes, allow_dev=False)
        rows[role] = {"decoder": engine._decoder_receipt(models[role], graph.parent / engine.PACKAGE, checker,
                                                        bind_bytes=True),
                      "imports": shipping.pe_imports(graph.parent / engine.PLAYER)}
    assert not models["stateless"].history
    sampled_model = models["sampled-history"]
    history, = sampled_model.history
    assert (history.operator_id, history.element_count, history.values_per_element) == (
        "nw.feedback.scene_image", 3840 * 2160, 4)
    assert (history.current_resource_id, history.previous_resource_id, history.initial_state) == (2, 3, b"")
    assert models["stateless"].audio_song == sampled_model.audio_song
    assert sum(ins.opcode == "frame.barrier" for ins in sampled_model.frame) == 5
    with pytest.raises(ValueError, match="offline native UHD"):
        engine.fixture_bytes(96, 64, sampled_uhd=True)

    tools = {key: "1" * 64 for key in ("CMAKE_TOOLCHAIN_FILE", "CMAKE_CXX_COMPILER", "CMAKE_LINKER",
                                      "NW_DXC_EXECUTABLE", "CMAKE_MAKE_PROGRAM")}
    tools["CMAKE_TOOLCHAIN_FILE"] = shipping.rs.sha(shipping.git(ROOT, "show", source + ":cmake/toolchains/msvc-x64.cmake"))
    receipt = {**engine.identity(source, two_arm=True), "arms": rows,
        "build_facts": {"effective": {**release_inputs.EXPECTED, "NW_BUILD_AUDIO": "OFF"}, "tools": tools}}

    def seal(value):
        value["files"] = shipping.inventory(out, excluded=(engine.RECEIPT,))
        raw = shipping.encode(value)
        (out / engine.RECEIPT).write_bytes(raw)
        return engine.sha(raw)

    def verify(value):
        digest = seal(value)
        monkeypatch.setattr(sys, "argv", ["engine_film.py", "uhd-verify", "--source", source,
                            "--root", str(out), "--receipt-sha256", digest, "--two-arm"])
        engine.main()

    run = shipping.subprocess.run

    def reject_delivered_launch(command, *args, **kwargs):
        assert str(out) not in str(command[0]), "verdict executed an artifact member"
        return run(command, *args, **kwargs)

    monkeypatch.setattr(shipping.subprocess, "run", reject_delivered_launch)
    verify(receipt)
    with pytest.raises(ValueError, match="independent producer output"):
        engine.uhd_verify(source, out, "0" * 64, two_arm=True)
    with pytest.raises(ValueError, match="foreign neutral UHD receipt"):
        engine.uhd_verify(source, out, seal(receipt))  # never auto-negotiate v2 on the old route
    for field, foreign in (("source", "0" * 40), ("tree", "0" * 40), ("run", "512"),
                           ("attempt", "2"), ("plan", "foreign-plan")):
        with pytest.raises(ValueError, match="foreign neutral UHD receipt"):
            verify({**receipt, field: foreign})
    for foreign_roles in ({"stateless": rows["stateless"]},
                          {**rows, "sampled-history-copy": rows["sampled-history"]}):
        with pytest.raises(ValueError, match="arm inventory"):
            verify({**receipt, "arms": foreign_roles})
    artifact_path = out / "sampled-history" / engine.PACKAGE
    original_package = artifact_path.read_bytes()
    artifact_path.unlink()
    with pytest.raises(ValueError, match="artifact inventory"):
        verify(receipt)
    artifact_path.write_bytes(original_package)

    destination = out / "sampled-history"
    originals = {name: (destination / name).read_bytes() for name in
                 (engine.PLAYER, engine.PACKAGE, engine.MANIFEST)}
    for name in originals:
        (destination / name).write_bytes((out / "stateless" / name).read_bytes())
    # Replacement has coherent PE/package/manifest, inventory and decoder row;
    # only independent authority for the sampled arm makes it inadmissible.
    with pytest.raises(ValueError, match="not standalone Common"):
        verify({**receipt, "arms": {**rows, "sampled-history": rows["stateless"]}})
    for name, raw in originals.items():
        (destination / name).write_bytes(raw)

    from nw11_production_binding import embedded_payloads

    image_body, _, _ = embedded_payloads(originals[engine.PLAYER])
    barrier_at = next(i for i, ins in enumerate(sampled_model.frame) if ins.opcode == "frame.barrier")
    for bad_model in (
        replace(sampled_model, history=(replace(history, previous_resource_id=4),)),
        replace(sampled_model, frame=sampled_model.frame[:barrier_at] + sampled_model.frame[barrier_at+1:]),
    ):
        # Construct deliberately invalid wire bytes. The real verifier below,
        # not this isolated fixture writer, is responsible for rejection.
        with monkeypatch.context() as writer:
            writer.setattr(nwp, "validate_package_model", lambda _: [])
            invalid = nwp.encode_package(bad_model)
        manifest = shipping.object_json(originals[engine.MANIFEST])
        manifest["package_sha256"] = engine.sha(invalid)
        exporter._refresh_manifest_sha256(manifest)
        manifest_raw = exporter.optimizer.manifest_bytes(manifest)
        artifact_path.write_bytes(invalid)
        (destination / engine.MANIFEST).write_bytes(manifest_raw)
        (destination / engine.PLAYER).write_bytes(exporter.embed_package(image_body, invalid, manifest_raw))
        with pytest.raises(nwp.PackageValidationError, match="native UHD"):
            verify(receipt)
    for name, raw in originals.items():
        (destination / name).write_bytes(raw)
    wrong = deepcopy(rows)
    wrong["sampled-history"]["decoder"]["package_sha256"] = rows["stateless"]["decoder"]["package_sha256"]
    with pytest.raises(ValueError, match="decoder receipt"):
        verify({**receipt, "arms": wrong})
