"""Focused NW-45 source witness and portable controls for its reusable custody."""
from contextlib import nullcontext
import json
import os
from pathlib import Path
import struct
import sys
import time
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
import focused_native_setup as setup
import nw45_point_shadow_native as witness
from point_shadow_reference import encoded


def test_focused_pair_records_failed_arm_and_capture_stage(tmp_path, monkeypatch):
    out = tmp_path / "pair"
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    identity = {"selector": witness.SELECTOR}
    bound = {"tools": {"reader": {"path": "owned-reader.exe"}}, "eligibility": {"adapter": {}}}
    total = witness.guard.Deadline(time.monotonic() + witness.TOTAL_SECONDS + 1, "test proof")
    previous = witness.native._command_deadline
    calls = []
    failure = ValueError("controlled capture failure")

    def prepare(*args, **kwargs):
        (out / "prepared.json").write_bytes(encoded({}))

    def check_tools(tools, deadline):
        deadline.remaining("read dxil.dll")

    def stop(_reader, package, *args, **kwargs):
        calls.append(package)
        raise failure

    monkeypatch.setattr(witness.focused, "setup_command", prepare)
    monkeypatch.setattr(witness.guard, "verify_tools", check_tools)
    monkeypatch.setattr(witness.native, "capture_session", stop)
    with pytest.raises(ValueError) as raised:
        witness.observe_pair(out, scratch, bound, identity, total)
    assert raised.value is failure
    receipt = setup.read(out / "receipt.json")
    assert receipt["status"] == "failed" and receipt["failure"] == str(failure)
    assert receipt["first_arm"] == "stock" and receipt["first_operation"] == "capture stock source frame at tick 540000"
    assert calls == [out / "stock/scene.nwp"]
    assert witness.native._command_deadline == previous


def test_private_focused_custody_requires_colocated_active_compiler(tmp_path):
    dxc = tmp_path / "dxc.exe"
    active = {}
    for key, path in (("reader", tmp_path / "reader.exe"), ("nw02", tmp_path / "nw02.exe"),
                      ("dxc", dxc), *((name, dxc.with_name(name)) for name in setup.DXC_FILES[1:])):
        path.write_text(key)
        active[key] = {"path": str(path), "sha256": setup.native.digest(path)}
    pinned = {"files": {name: dict(active[key]) for name, key in zip(setup.DXC_FILES, ("dxc", *setup.DXC_FILES[1:]), strict=True)}}
    assert setup.recorded_tools({"tools": active}, pinned) == active
    for name in setup.DXC_FILES[1:]:
        changed = tmp_path / ("other-" + name)
        changed.write_text(name)
        pinned["files"][name]["path"] = str(changed)
        active[name]["path"] = str(changed)
        with pytest.raises(ValueError, match="outside their executable distribution"):
            setup.recorded_tools({"tools": active}, pinned)
        pinned["files"][name]["path"] = active[name]["path"] = str(dxc.with_name(name))
        changed = dxc.with_name(name)
        changed.write_text("substitution")
        with pytest.raises(ValueError, match=name + " changed"):
            setup.guard.verify_tools(active)
        changed.write_text(name)


def test_focused_evidence_rejects_foreign_attempt_and_resealed_members(tmp_path, monkeypatch):
    context = {"role": "focused-tests", "event": "workflow_dispatch", "source_sha": "a"*40, "head_sha": "a"*40,
               "tree": "b"*40, "base_sha": "c"*40, "run_id": "123", "run_attempt": "2",
               "repository": "example/nodewerk", "pr_number": 224}
    monkeypatch.setattr(setup.development, "git", lambda _root, _command, revision:
                        context["tree"] if revision == "HEAD^{tree}" else context["source_sha"])
    selector = witness.SELECTOR
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    member = evidence / "raw.json"
    member.write_bytes(encoded({"source": "original"}))
    receipt = tmp_path / "focused-receipt.json"
    receipt.write_bytes(encoded({"schema": "nodewerk-focused-tests-v1", "exit_code": 0, "selection_failure": None,
        "identity": context, "requested": [selector], "collected": [selector],
        "results": {selector: {"setup": "passed", "call": "passed", "teardown": "passed"}}}))
    seal = setup.guard.Deadline(time.monotonic() + 10, "test seal")
    selected = {**context, "selector": selector}
    setup.seal(evidence, witness.ROLE, selected, seal)
    assert setup.receive(evidence, receipt, witness.ROLE, selector, {"run_attempt": "2"}) == selected
    with pytest.raises(ValueError, match="foreign focused"):
        setup.receive(evidence, receipt, witness.ROLE, selector, {"run_attempt": "1"})
    member.write_bytes(encoded({"source": "swapped"}))
    with pytest.raises(ValueError, match="payload custody differs"):
        setup.receive(evidence, receipt, witness.ROLE, selector, {"run_attempt": "2"})
    setup.seal(evidence, witness.ROLE, {**selected, "run_attempt": "1"}, seal)
    with pytest.raises(ValueError, match="payload custody differs"):
        setup.receive(evidence, receipt, witness.ROLE, selector, {"run_attempt": "2"})


def test_reduced_gallery_preserves_exact_source_and_rejects_each_pixel_counterexample(tmp_path):
    variants = witness.source.reduced_sources((ROOT / witness.source.SOURCE).read_bytes())
    oracle = witness.reference(variants)
    assert oracle["source_sha256"]["stock"] == witness.source.STOCK_WITNESS_SHA
    assert oracle["trace"]["selected"] == [[witness.source.RECEIVER, None],
           [witness.source.RECEIVER, witness.source.RIB], [witness.source.ROOF, None]]
    assert oracle["tick"] == 540000 and oracle["tolerance"] == .004
    path = tmp_path / "frame.rgba32f"
    width, height = witness.source.EXTENT
    sample = bytearray(struct.pack("<4f", 0, 0, 0, 1) * (width*height))
    for (x,y), rgb in zip(witness.source.ANCHORS, witness.RGB["selected"], strict=True):
        struct.pack_into("<3f", sample, 16*(y*width+x), *rgb)
    # Ordinary film readback remains linear outside the frozen interior anchors.
    struct.pack_into("<3f", sample, 0, 1.46525, 1.284418, 1.103586)
    path.write_bytes(sample)
    assert witness.compare_frame(path, "selected")["bytes"] == 230400
    for index, donor in witness.NEGATIVES:
        changed = bytearray(sample)
        x,y = witness.source.ANCHORS[index]
        struct.pack_into("<3f", changed, 16*(y*width+x), *witness.RGB[donor][index])
        path.write_bytes(changed)
        with pytest.raises(ValueError, match="predeclared source RGB"):
            witness.compare_frame(path, "selected")


def test_fhd_donors_are_independently_lowered_at_the_late_repeated_slot(tmp_path):
    revision = setup.development.git(ROOT, "rev-parse", "HEAD")
    target = witness.shipping_target(revision)
    witness.distribution.stage_sources(ROOT, target, tmp_path)
    roles, slot, selected = witness.fhd_roles(target, tmp_path, tmp_path / "donors")
    assert slot == 28 and set(roles) == {"stock", "wrong-mask"}
    assert all(r.entry_point == "CSMain" and r.target == "cs_6_0" for r in (*roles.values(), selected))
    assert len({r.hlsl_sha256 for r in (*roles.values(), selected)}) == 3


def test_offline_fhd_keeps_a_closed_independent_seal_and_selector(tmp_path, monkeypatch, capsys):
    identity = {"role": "focused-tests", "event": "workflow_dispatch", "source_sha": "a" * 40,
                "head_sha": "a" * 40, "tree": "b" * 40, "base_sha": "c" * 40, "run_id": "123",
                "run_attempt": "1", "repository": "example/nodewerk", "pr_number": 224}
    selector = witness.FHD_SELECTOR
    context = {**identity, "selector": selector}
    compiler = {"dxc": "offline compiler evidence"}
    monkeypatch.setattr(setup, "focused_context", lambda selected: {**identity, "selector": selected})
    monkeypatch.setattr(setup.development, "git", lambda _, command, revision:
                        identity["source_sha"] if revision == "HEAD" else identity["tree"])
    monkeypatch.setenv("FOCUSED_TESTS_JSON", json.dumps([selector]))
    clock = [10.0]
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    seal = setup.seal
    deadlines = []

    def prepare(out, scratch, received, deadline):
        assert received == context and deadline.expires - time.monotonic() == witness.FOCUSED_SECONDS
        out.mkdir()
        (out / "offline-test.json").write_bytes(encoded(compiler))
        return compiler

    def export(out, scratch, tools, received, deadline):
        assert tools == compiler and received == context
        out.mkdir()
        (out / "offline-test.json").write_bytes(encoded({"format": "test artifact"}))
        clock[0] += 3
        return 3

    def finish(out, role, received, deadline):
        assert role == witness.FHD_ROLE and received == context
        deadlines.append(deadline.expires - time.monotonic())
        if out.name == "expired":
            clock[0] += witness.EVIDENCE_SECONDS + 1
        seal(out, role, received, deadline)

    monkeypatch.setattr(witness, "build_fhd_setup", prepare)
    monkeypatch.setattr(witness, "run_fhd_stage", export)
    monkeypatch.setattr(setup, "seal", finish)
    monkeypatch.setattr(witness, "observe_pair", lambda *a, **k: pytest.fail("offline proof rendered a frame"))
    monkeypatch.setattr(setup, "build_reader", lambda *a, **k: pytest.fail("offline proof built a reader"))
    focused = tmp_path / "focused-receipt.json"
    run = {"schema": "nodewerk-focused-tests-v1", "exit_code": 0, "selection_failure": None,
           "identity": identity, "requested": [selector], "collected": [selector],
           "results": {selector: {"setup": "passed", "call": "passed", "teardown": "passed"}}}
    monkeypatch.setattr(witness, "verify_fhd_setup", lambda path, received: setup.read(path / "offline-test.json"))
    monkeypatch.setattr(witness, "verify_fhd", lambda path, received, tools, archive: {"tools": tools, "archive": archive})

    args = [str(focused), "--run", "123", "--attempt", "1",
            "--repository", identity["repository"], "--base", identity["base_sha"]]
    # Use a real sealed boundary for the numeric lookalikes, including True == 1.
    for number in (224, 1, 236):
        identity["pr_number"] = context["pr_number"] = number
        expected = {"run_id": "123", "pr_number": number}
        out = tmp_path / str(number)
        witness.run_offline_fhd(out)
        assert {p.name for p in out.iterdir()} == {"setup", "fhd", "receipt.json", witness.payload.FILE}
        focused.write_bytes(encoded(run))
        assert witness.verify_offline_fhd(out, focused, expected, archive="Linux pin") == {
            "role": witness.FHD_ROLE, "identity": context, "fhd": {"tools": compiler, "archive": "Linux pin"}}
        if number == 224:
            witness.main([str(out), *args, "--offline-fhd"])
        lookalike = True if number == 1 else float(number)
        focused.write_bytes(encoded({**run, "identity": {**identity, "pr_number": lookalike}}))
        with pytest.raises(ValueError, match="received offline FHD PR"):
            witness.verify_offline_fhd(out, focused, expected)

    for invalid in ({}, *({"pr_number": value} for value in (True, False, 236.0, "236", 0, -1, None))):
        with pytest.raises(ValueError, match="expected offline FHD PR"):
            witness.verify_offline_fhd(out, tmp_path / "absent", invalid)
        with monkeypatch.context() as pins:
            pins.setattr(setup, "focused_context", lambda selected: {"selector": selected, **invalid})
            with pytest.raises(ValueError, match="positive integer PR"):
                witness.run_offline_fhd(tmp_path / "invalid")
        received = {key: value for key, value in identity.items() if key != "pr_number"}
        focused.write_bytes(encoded({**run, "identity": {**received, **invalid}}))
        with pytest.raises(ValueError, match="foreign focused|received offline FHD PR"):
            witness.verify_offline_fhd(out, focused, expected)
    focused.write_bytes(encoded(run))
    for wrong in ({"run_id": "124"}, {"pr_number": 224}):
        with pytest.raises(ValueError, match="foreign focused"):
            witness.verify_offline_fhd(out, focused, {**expected, **wrong})
    for key in ("requested", "collected"):
        focused.write_bytes(encoded({**run, key: [selector, witness.SELECTOR]}))
        with pytest.raises(ValueError, match="single NW-45 FHD test"):
            witness.verify_offline_fhd(out, focused, expected)
    with monkeypatch.context() as pins:
        pins.setenv("FOCUSED_TESTS_JSON", json.dumps([selector, witness.SELECTOR]))
        with pytest.raises(ValueError, match="select only"):
            witness.run_offline_fhd(tmp_path / "multiple")

    args = [str(out), *args]
    focused.write_bytes(encoded(run))
    witness.main([*args, "--offline-fhd", "--pr", "236"])
    with pytest.raises(ValueError, match="foreign focused"):
        witness.main([*args, "--offline-fhd"])
    with pytest.raises(SystemExit) as failure:
        witness.main([*args, "--pr", "236"])
    assert failure.value.code == 2
    with monkeypatch.context() as pins:
        pins.setattr(setup, "receive", lambda *args: context)
        with pytest.raises(ValueError, match="capture belongs to PR #224"):
            witness.verify_focused(out, focused, expected)

    expired = tmp_path / "expired"
    with pytest.raises(ValueError, match="seal offline FHD payload deadline expired"):
        witness.run_offline_fhd(expired)
    assert not (expired / witness.payload.FILE).exists()
    assert setup.read(expired / "receipt.json")["status"] == "failed"
    assert deadlines == [witness.EVIDENCE_SECONDS] * 4
    console = capsys.readouterr().out
    for phase in ("private graph helper and compiler", "shipping export and donor checks", "seal offline FHD payload"):
        assert f"START NW-45 FHD {phase}" in console and f"END NW-45 FHD {phase} elapsed=" in console
    assert "FAIL NW-45 FHD seal offline FHD payload elapsed=" in console


def test_offline_fhd_setup_builds_only_the_pinned_graph_helper(tmp_path, monkeypatch):
    context = {"source_sha": "a" * 40, "selector": witness.FHD_SELECTOR}
    bootstrap = tmp_path / "nw01-bootstrap-provenance.json"
    bootstrap.write_bytes(encoded({"schema_version": "1", "source_commit": context["source_sha"]}))
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    files = {}
    for name in setup.DXC_FILES:
        path = tmp_path / name
        path.write_text(name, encoding="ascii")
        files[name] = {"path": str(path), "sha256": witness.digest(path.read_bytes())}
    llvm = "C:/Program Files/LLVM/bin"
    linker_alias = "C:/PROGRA~1/LLVM/bin/lld-link.exe"
    for name in ("clang-cl.exe", "lld-link.exe", "ninja.exe"):
        files[name] = {"path": f"{llvm}/{name}", "sha256": "a" * 64}
    toolchain = {"files": files, "bootstrap_sha256": witness.digest(bootstrap.read_bytes())}
    monkeypatch.setattr(witness.native, "toolchain", lambda *a: toolchain)
    monkeypatch.setattr(witness.shutil, "which", lambda exe: str(tmp_path / exe))
    monkeypatch.setattr(witness.runner_budget, "build_slots", lambda: 2)
    monkeypatch.setattr(setup, "tracked_inputs", lambda inputs: ["CMakeLists.txt"])
    monkeypatch.setattr(witness.reader_proof, "source_objects", lambda sources: {key: "b" * 40 for key in sources})
    monkeypatch.setattr(witness.compiler, "_verified_nw02_executable", lambda *a, **k: nullcontext())
    monkeypatch.setattr(witness, "resolve_fhd_tool", lambda path: files["lld-link.exe"]["path"]
                        if path == linker_alias else path)
    commands = []

    def build(work, terminal, argv, *, cwd, log):
        commands.append(list(argv))
        runtime = argv[4] if "--preset" in argv else argv[2]
        log.write_text("checked fake command output", encoding="ascii")
        if "--preset" in argv:
            metadata = runtime / "CMakeFiles/4.0"
            metadata.mkdir(parents=True)
            (metadata / "CMakeCXXCompiler.cmake").write_text(
                f'set(CMAKE_CXX_COMPILER "{llvm}/clang-cl.exe")\n'
                f'set(CMAKE_LINKER "{llvm}/lld-link.exe")\n'
                f'set(CMAKE_CXX_COMPILER_LINKER "{linker_alias}")\n', encoding="ascii")
            (runtime / "CMakeCache.txt").write_text(
                "CMAKE_BUILD_TYPE:STRING=Debug\nNW_BUILD_PROFILE:STRING=dev\nNW_ENABLE_DLSS:BOOL=OFF\n"
                "NW_ACTIVE_TOOLCHAIN_ID:STRING=clang-cl-lld\nCMAKE_GENERATOR:INTERNAL=Ninja\n"
                f"CMAKE_MAKE_PROGRAM:FILEPATH={llvm}/ninja.exe\nCMAKE_CACHEFILE_DIR:INTERNAL={runtime.as_posix()}\n",
                encoding="ascii")
        else:
            (runtime / "nw_graph_cli.exe").write_bytes(b"mock pinned helper")

    monkeypatch.setattr(setup, "setup_command", build)
    out = tmp_path / "setup"
    scratch = tmp_path / "private"
    runtime = scratch / "graph-helper"
    total = witness.guard.Deadline(time.monotonic() + witness.FOCUSED_SECONDS, "test offline FHD")
    tools = witness.build_fhd_setup(out, scratch, context, total)
    assert commands == [["cmake", "--preset", "clang-cl-dev", "-B", runtime],
                        ["cmake", "--build", runtime, "--target", "nw_graph_cli", "--parallel", "2"]]
    assert witness.verify_fhd_setup(out, context) == tools
    setup_receipt = setup.read(out / "setup.json")
    bindings = setup_receipt["tool_paths"]
    assert bindings["compiler:CMAKE_CXX_COMPILER_LINKER"] == {
        "observed": linker_alias, "pinned": files["lld-link.exe"]}
    forged = {**bindings, "compiler:CMAKE_CXX_COMPILER_LINKER": bindings["compiler:CMAKE_LINKER"]}
    (out / "setup.json").write_bytes(encoded({**setup_receipt, "tool_paths": forged}))
    with pytest.raises(ValueError, match="tool path bindings differ"):
        witness.verify_fhd_setup(out, context)
    (out / "setup.json").write_bytes(encoded(setup_receipt))
    with pytest.raises(ValueError, match="differs from pinned lld-link.exe"):
        witness.fhd_tool_bindings(out, toolchain, tools["nw02"]["path"], resolve=lambda path: path)
    with pytest.raises(ValueError, match="outside its configured build directory"):
        witness.fhd_tool_bindings(out, toolchain, "C:/foreign/nw_graph_cli.exe")
    metadata = out / "CMakeCXXCompiler.cmake"
    original_metadata = metadata.read_text(encoding="utf-8")
    metadata.write_text(original_metadata.replace(linker_alias, "C:/Unpinned/LLVM/bin/lld-link.exe"), encoding="utf-8")
    with pytest.raises(ValueError, match="invalid observed offline helper tool path"):
        witness.fhd_tool_bindings(out, toolchain, tools["nw02"]["path"])
    metadata.write_text(original_metadata, encoding="utf-8")
    assert set(tools) == {"nw02", "dxc", *setup.DXC_FILES[1:]}
    (out / "reader.exe").write_bytes(b"unexpected reader")
    with pytest.raises(ValueError, match="unexpected offline helper evidence inventory"):
        witness.verify_fhd_setup(out, context)


def test_offline_fhd_preserves_the_first_real_donor_command_failure(tmp_path, monkeypatch, capsys):
    context = {"source_sha": "a" * 40, "pr_number": 224, "selector": witness.FHD_SELECTOR}
    tools = {"nw02": {"path": "owned-helper.exe", "sha256": "b" * 64}, "dxc": {"path": "dxc.exe"}}
    monkeypatch.setenv("FOCUSED_TESTS_JSON", json.dumps([witness.FHD_SELECTOR]))
    monkeypatch.setattr(setup, "focused_context", lambda selected: context)
    monkeypatch.setattr(witness, "build_fhd_setup", lambda *a: tools)
    monkeypatch.setattr(witness, "shipping_target", lambda *a: {})
    monkeypatch.setattr(witness.distribution, "stage_sources", lambda *a: None)
    monkeypatch.setattr(witness.distribution, "verify_sources", lambda *a: None)
    monkeypatch.setattr(witness.distribution, "film_source", lambda *a: Path("film.nwgraph"))
    monkeypatch.setattr(witness.distribution, "pe_imports", lambda *a: [])
    monkeypatch.setattr(witness.guard, "verify_tools", lambda *a: None)
    monkeypatch.setattr(witness.compiler, "_verified_nw02_executable", lambda *a, **k: nullcontext())
    shader = SimpleNamespace(entry_point="CSMain")
    monkeypatch.setattr(witness, "fhd_roles", lambda *a: ({"stock": shader, "wrong-mask": shader}, 28, shader))
    package = SimpleNamespace(capability=SimpleNamespace(toolchain_identity="dxc:1.8.2407.7"), shaders=[shader] * 40)
    monkeypatch.setattr(witness.nwp, "decode_package", lambda *a, **k: package)
    real_command = setup.setup_command
    scratch_paths = []

    def command(work, cleanup, argv, *, cwd, log, **kwargs):
        if log.name == "export.log":
            player = argv[4]
            player.write_bytes(b"mock finished FHD")
            export = player.with_suffix(".export")
            export.mkdir()
            for name in ("film.nwp", "composition.json"):
                (export / name).write_bytes(b"mock export member")
        else:
            real_command(work, cleanup, argv, cwd=cwd, log=log, **kwargs)

    def compile_donor(shader, stem, folder, compiler, *, run):
        scratch_paths.append(folder)
        folder.mkdir()
        run([sys.executable, "-c", "print('x' * 17000); print('first donor diagnostic'); raise SystemExit(17)"],
            cwd=folder, log=folder / "compile.log")

    monkeypatch.setattr(setup, "setup_command", command)
    monkeypatch.setattr(witness, "compile_windows_source", compile_donor)
    out = tmp_path / "evidence"
    with pytest.raises(ValueError, match="compile exited 17"):
        witness.run_offline_fhd(out)
    assert len(scratch_paths) == 1 and not scratch_paths[0].exists()
    assert not (out / witness.payload.FILE).exists() and not (out / "fhd/wrong-mask").exists()
    assert setup.read(out / "receipt.json")["first_phase"] == "shipping export and donor checks"
    cause = setup.read(out / "fhd/stock/failure.json")
    assert cause["operation"] == "compile" and cause["arm"] == "stock" and "compile exited 17" in cause["failure"]
    assert json.loads(cause["command"])[:2] == [sys.executable, "-c"]
    assert cause["output"].strip().endswith("first donor diagnostic") and cause["omitted_output_bytes"] > 0
    assert len(cause["output"].encode()) <= witness.FHD_FAILURE_TAIL_BYTES
    console = capsys.readouterr().out
    assert "START NW-45 FHD stock donor" in console and "FAIL NW-45 FHD stock donor" in console
    assert "FAIL NW-45 FHD shipping export and donor checks" in console and "START NW-45 FHD wrong-mask donor" not in console


@pytest.mark.skipif(sys.platform != "win32" or os.environ.get("GITHUB_ACTIONS") != "true",
                    reason="explicit authenticated Windows source and native linked delivery qualification")
def test_nw45_reduced_source_pair_and_fhd_receiving_windows():
    witness.run_focused((ROOT / "build/pr-focused/evidence/nw45-point-shadow").resolve())


@pytest.mark.skipif(sys.platform != "win32" or os.environ.get("GITHUB_ACTIONS") != "true",
                    reason="explicit authenticated Windows offline linked delivery qualification")
def test_nw45_offline_fhd_and_donors_windows():
    witness.run_offline_fhd((ROOT / "build/pr-focused/evidence/nw45-point-shadow-fhd").resolve())
