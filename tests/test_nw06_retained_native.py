"""Portable validation of native-observation bytes, without native claims."""
from pathlib import Path
from copy import deepcopy
from dataclasses import replace
import json
import struct
import sys
from types import SimpleNamespace

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"tools/ci"),str(ROOT/"tools")]
import debris_retained_native as observer
import debris_retained_geometry as geometry
import product_plan
from test_nw06_retained_wire import standalone


def test_asymmetric_rgb_roundtrip_and_png_preserve_original_unorm_codes():
    # Odd channels distinguish RGB packing from grayscale, channel swaps and
    # the incorrect six-bit Bunt mip reduction on the retained-image boundary.
    original=bytes((17,103,251,255,1,7,129,0))
    raw=struct.pack("<8f",*(v/255 for v in original))
    assert observer.recovered_rgba8(raw,2,1)==original
    result=observer.png(original,2,1)
    assert result[:8]==b"\x89PNG\r\n\x1a\n"
    assert struct.unpack_from(">II",result,16)==(2,1)


@pytest.mark.parametrize("value",[float("nan"),float("inf"),-.01,1.01,.5])
def test_bad_presented_output_is_never_promoted_to_capture(value):
    raw=struct.pack("<4f",value,0,0,1)
    with pytest.raises(ValueError,match="channel|UNORM8"):
        observer.recovered_rgba8(raw,1,1)
    with pytest.raises(ValueError,match="wrong extent"):
        observer.recovered_rgba8(raw[:-1],1,1)


def test_existing_preview_ready_protocol_has_no_synthetic_ok_field():
    ready={"event":"ready","package_sha256":"a"*64,"adapter_identity_queried":True,
           "adapter_vendor_id":0x1414,"adapter_device_id":0x8c,"adapter_subsystem_id":0,
           "adapter_luid_low":7,"adapter_luid_high":0,"adapter_is_software":True,
           "driver_version":"10.0.26100.1","windows_build_number":26100}
    assert observer.ready_adapter(ready,"a"*64)=={key:ready[key] for key in observer.ADAPTER_KEYS}
    for changed in ({**ready,"package_sha256":"b"*64},{**ready,"adapter_identity_queried":False},
                    {key:value for key,value in ready.items() if key!="adapter_luid_low"}):
        with pytest.raises(ValueError,match="adapter"):
            observer.ready_adapter(changed,"a"*64)


def test_hosted_reader_reuse_authenticates_build_without_borrowing_draw_result(tmp_path):
    reader=tmp_path/"nodewerk-studio-preview.exe"
    reader.write_bytes(b"unit-test build identity; not executable")
    identity={"bootstrap_sha256":"d"*64,"files":{"dxc.exe":{"sha256":"e"*64}}}
    toolchain=tmp_path/"toolchain.json"
    toolchain.write_text(json.dumps(identity),encoding="utf-8")
    revision,tree="a"*40,"b"*40
    producer={"format":"nodewerk.bunt-raster-native","version":1,"revision":revision,"tree":tree,
              "status":"stopped","phase":"native-capture",
              "reader":{"path":str(reader),"sha256":observer.native_inputs.digest(reader)},
              "toolchain_sha256":observer.native_inputs.digest(toolchain)}
    result=observer.authenticate_reader_build(producer,reader,revision,tree,identity,tmp_path)
    assert result["producer_status"]=="stopped"
    assert result["scope"]=="current stock-reader build only"
    for key,value in (("revision","c"*40),("tree","c"*40),("reader",{}),
                      ("toolchain_sha256","f"*64)):
        changed=deepcopy(producer);changed[key]=value
        with pytest.raises(ValueError,match="reader build"):
            observer.authenticate_reader_build(changed,reader,revision,tree,identity,tmp_path)
    with pytest.raises(ValueError,match="toolchain"):
        observer.authenticate_reader_build(producer,reader,revision,tree,{**identity,"extra":True},tmp_path)
    reader.write_bytes(b"different build")
    with pytest.raises(ValueError,match="executable changed"):
        observer.authenticate_reader_build(producer,reader,revision,tree,identity,tmp_path)


def test_retained_native_stage_remains_selected_after_unrelated_diagnostic_failure():
    import re
    # Match the checked-in workflow's step boundaries, as the existing CI
    # contract tests do. The portable runner installs pytest, not PyYAML.
    workflow=(ROOT/".github/workflows/ci.yml").read_text(encoding="utf-8")
    native=workflow.split("\n  windows-native-proofs:\n",1)[1]
    native=re.split(r"(?m)^  [a-z][a-z0-9-]+:\s*$",native,maxsplit=1)[0]
    [stage]=[step for step in native.split("\n    - ")
             if step.startswith("name: Observe the retained Debris house and fragment receiver\n")]
    [condition]=re.findall(r"(?m)^      if: (.+(?:\n        .+)*)",stage)
    assert "!cancelled()" in condition
    assert "release_samples['debris-village-study']" in condition
    continued=re.findall(r"(?m)^      continue-on-error: (.+)$",stage)
    assert continued in ([],["false"])
    assert "--reader-receipt" in stage and "--expected-revision" in stage
    assert "--geometry-pair" in stage and "timeout-minutes: 12" in stage
    assert "--persistence" not in stage

    def selected(path, *, cancelled=False):
        plan = product_plan.make("pull_request", [path], "a"*40, "b"*40, "c"*40)
        expression = condition.removeprefix(">-").strip()
        expression = expression.replace("!cancelled()", str(not cancelled))
        expression = expression.replace("fromJSON(needs.plan.outputs.plan).groups.core", str(plan["groups"]["core"]))
        expression = expression.replace("fromJSON(needs.plan.outputs.plan).release_samples['debris-village-study']",
                                        str("debris-village-study" in plan["release_samples"]))
        assert all(term.strip() in {"True", "False"} for term in expression.split("&&"))
        return plan["jobs"]["windows-native-proofs"] and all(term.strip() == "True" for term in expression.split("&&"))

    for path in ("tools/ci/debris_retained_geometry.py", "tools/ci/debris_retained_geometry_reference.py"):
        assert selected(path)
        assert not selected(path, cancelled=True)
    assert not selected("README.md")
    assert not selected("samples/theta/theta.nwgraph")


@pytest.fixture(scope="module")
def observation_packages():
    """Source-lowered wire fixtures with synthetic shader containers."""
    documents = observer.paired_sources(observer.DEFAULT_SOURCE)
    neutral = geometry.ref.neutral_document()
    for mode in ("literal", "recipe"):
        document, diagnostics = observer.compiler.parse_graph_text(geometry.ref.source_text(neutral, mode).decode())
        assert not diagnostics
        documents[mode] = document
    packages = {}
    for mode, document in documents.items():
        model = standalone(document=document)
        if mode == "retained_level0":
            # The synthetic container helper emits identical bytes for both
            # view outputs. Differentiate their synthetic container signatures.
            model = replace(model, shaders=[
                replace(shader, blob=shader.blob[:4] + bytes([shader.blob[4] ^ 1]) + shader.blob[5:])
                if shader.entry_point == "RetainedOutputCS" else shader for shader in model.shaders
            ])
        packages[mode] = observer.nwp.encode_package(replace(model, flags=1))
    return packages


@pytest.fixture
def observation_cli(tmp_path, monkeypatch, observation_packages):
    """Drive the CLI through hosted provenance with inert tool and capture boundaries."""
    monkeypatch.setattr(observer, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    rev, tree = [observer.subprocess.check_output(
        ["git", "-C", str(ROOT), "rev-parse", ref], text=True).strip() for ref in ("HEAD", "HEAD^{tree}")]
    monkeypatch.setattr(observer.native_inputs, "git", lambda *_: "")
    reader = tmp_path / "nodewerk-studio-preview.exe"
    dxc = tmp_path / "dxc.exe"
    nw02 = tmp_path / "nw02.exe"
    for tool in (reader, dxc, nw02):
        tool.write_bytes(("inert test file " + tool.name).encode())
    bootstrap = tmp_path / "bootstrap.json"
    observer.save(bootstrap, {"schema_version": "1", "source_commit": rev})
    toolchain = tmp_path / "toolchain.json"
    identity = {"bootstrap_sha256": observer.native_inputs.digest(bootstrap),
                "files": {"dxc.exe": {"path": str(dxc), "sha256": observer.native_inputs.digest(dxc)}}}
    observer.save(toolchain, identity)
    producer = tmp_path / "producer.json"
    observer.save(producer, {"format": "nodewerk.bunt-raster-native", "version": 1, "revision": rev, "tree": tree,
                            "status": "stopped", "phase": "native-capture",
                            "reader": {"path": str(reader), "sha256": observer.native_inputs.digest(reader)},
                            "toolchain_sha256": observer.native_inputs.digest(toolchain)})
    monkeypatch.setattr(observer.native_inputs, "toolchain", lambda *_: identity)
    monkeypatch.setattr(geometry.compiler, "_ensure_nw02_digest_binary", lambda: nw02)
    clock = SimpleNamespace(now=0.0)
    monkeypatch.setattr(geometry, "time", SimpleNamespace(monotonic=lambda: clock.now))
    output = tmp_path / "observed"
    builds, sessions = [], []
    compile_report = {"source_graph": {"semantic_digest_test_identity": False,
                                       "canonical_semantic_digest": "a"*64}}

    def stock_compile(source, package, *, dxc_executable, report_path):
        assert source.is_file() and dxc_executable == str(dxc)
        builds.append(package.stem)
        package.write_bytes(observation_packages[package.stem])
        observer.save(report_path, compile_report)
        return compile_report

    def stock_capture(actual_reader, package, ticks, folder, receipt):
        assert actual_reader == reader and package.stem == folder.name
        sessions.append((folder.name, tuple(ticks)))
        folder.mkdir()
        captures = []
        for occurrence, tick in enumerate(ticks):
            image = folder / f"occurrence_{occurrence}.rgba32f"
            image.write_bytes(struct.pack("<I", tick if folder.name == "receiver" else 0))
            captures.append({"tick": tick, "nonblack_pixels": 1, "chromatic_pixels": 1,
                             "raw_sha256": observer.sha(image.read_bytes()),
                             "rgba8_sha256": observer.sha(image.read_bytes())})
        record = {"view": folder.name, "captures": captures}
        receipt.setdefault("sessions", []).append(record)
        return record

    def neutral_compile(folder, _deadline, _cleanup, record):
        builds.append(folder.name)
        record["builds_started"] += 1
        (folder / "geometry.nwp").write_bytes(observation_packages[folder.name])
        observer.save(folder / "build.json", compile_report)

    def neutral_capture(folder, _tools, _reference, record, stage, _cleanup, matching_adapter):
        sessions.append((folder.name, geometry.ref.TICKS))
        ready = {"event": "ready", "package_sha256": record["package_sha256"], "adapter_identity_queried": True,
                 "adapter_vendor_id": 0x1414, "adapter_device_id": 0x8c, "adapter_subsystem_id": 0,
                 "adapter_luid_low": 7, "adapter_luid_high": 0, "adapter_is_software": True,
                 "driver_version": "10.0.26100.1", "windows_build_number": 26100}
        adapter = geometry.adapter_identity(ready, record["package_sha256"], "ready")
        assert matching_adapter == (None if folder.name == "literal" else adapter)
        stage("ready and INIT readback", 60)
        roles = {}
        for name, length in geometry.ref.INIT_FILES.items():
            path = folder / name
            path.write_bytes(bytes(length))
            roles[name] = {"bytes": length, "sha256": observer.sha(path.read_bytes()), "checked": True}
        captures = [{"tick": tick, "pose_bytes": 128, "image_bytes": 20736, "checked": True}
                    for tick in geometry.ref.TICKS]
        stage("normal shutdown", 10)
        record.update(adapter=adapter, sessions_started=1, frames_submitted=len(captures),
                      frames_captured=len(captures), frames_checked=len(captures), init_roles=roles, captures=captures)

    monkeypatch.setattr(observer.compiler, "compile_package", stock_compile)
    monkeypatch.setattr(observer, "capture", stock_capture)
    original_arm_compile = geometry.compile_package
    monkeypatch.setattr(geometry, "compile_package", neutral_compile)
    monkeypatch.setattr(geometry, "capture_geometry", neutral_capture)
    args = ["--reader", str(reader), "--dxc", str(dxc), "--output", str(output)]
    hosted = ["--reader-receipt", str(producer), "--bootstrap-provenance", str(bootstrap), "--expected-revision", rev]
    return SimpleNamespace(args=args, hosted=hosted, output=output, clock=clock, builds=builds, sessions=sessions,
                           producer=producer, original_arm_compile=original_arm_compile)


def read_receipt(path):
    return json.loads(path.read_bytes())


@pytest.mark.parametrize(("mode", "ticks", "frames"), [
    ("default", (0,), 2), ("persistence", (0, 352548, 0), 6), ("hosted-stock", (0,), 2),
], ids=["default", "persistence", "hosted-stock"])
def test_real_cli_keeps_stock_observations_independent_of_geometry(observation_cli, capsys, mode, ticks, frames):
    cli = observation_cli
    options = {"default": [], "persistence": ["--persistence"], "hosted-stock": cli.hosted}
    assert observer.main([*cli.args, *options[mode]]) in (None, 0)
    receipt = read_receipt(cli.output / "observation.json")
    assert cli.builds == ["receiver", "retained_level0"]
    assert cli.sessions == [("retained_level0", ticks), ("receiver", ticks)]
    assert receipt["status"] == "pass" and receipt["persistence_requested"] == (mode == "persistence")
    assert "geometry_pair" not in receipt and "geometry_pair_requested" not in receipt
    assert not (cli.output / "literal").exists() and not (cli.output / "recipe").exists()
    assert json.loads(capsys.readouterr().out)["native_frames"] == frames


def test_real_cli_seals_hosted_pair_after_two_stock_captures(observation_cli, monkeypatch, capsys):
    cli = observation_cli
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    original = geometry.install_receipt

    def install(staged, destination):
        original(staged, destination)
        if destination.name == "observation.json":
            cli.clock.now += 1

    monkeypatch.setattr(geometry, "install_receipt", install)
    assert observer.main([*cli.args, *cli.hosted, "--geometry-pair"]) in (None, 0)
    receipt = read_receipt(cli.output / "observation.json")
    pair = receipt["geometry_pair"]
    literal_path = cli.output / "literal" / "receipt.json"
    literal = read_receipt(literal_path)
    recipe = read_receipt(cli.output / "recipe" / "receipt.json")
    assert cli.builds == ["receiver", "retained_level0", "literal", "recipe"]
    assert cli.sessions == [("retained_level0", (0,)), ("receiver", (0,)),
                            ("literal", (0, 634587, 705096, 0)), ("recipe", (0, 634587, 705096, 0))]
    assert receipt["hosted_reader_binding"]["producer_status"] == "stopped"
    assert receipt["status"] == pair["status"] == literal["status"] == recipe["status"] == "pass"
    assert receipt["geometry_pair_requested"] is True
    assert pair["arms_started"] == pair["builds_started"] == pair["sessions_started"] == 2
    assert pair["frames_submitted"] == pair["frames_captured"] == pair["frames_checked"] == 8
    assert pair["capture_bytes"] == 194016
    assert literal["bindings"] == recipe["bindings"] == pair["bindings"]
    assert literal["adapter"] == recipe["adapter"]
    assert pair["calibration_sha256"] == recipe["calibration_sha256"] == observer.sha(literal_path.read_bytes())
    assert set(recipe["package_negative_controls"]) == {"face_index", "normal_csr", "recipe_owner"}
    timing, summary = map(json.loads, capsys.readouterr().out.splitlines())
    assert timing["elapsed_seconds_including_terminal_publication"] > pair["elapsed_before_seal_seconds"]
    assert summary["native_frames"] == 10 and summary["status"] == "pass"


@pytest.mark.parametrize("options", [[], ["--persistence"]], ids=["missing-provenance", "mixed-mode"])
def test_real_cli_rejects_invalid_geometry_options(observation_cli, options):
    cli = observation_cli
    provenance = cli.hosted if options else []
    with pytest.raises(SystemExit) as failure:
        observer.main([*cli.args, *provenance, "--geometry-pair", *options])
    assert failure.value.code == 2
    assert not cli.output.exists() and not cli.builds and not cli.sessions


@pytest.mark.parametrize("failure_point", ["reader-provenance", "first-stock-capture"])
def test_selected_geometry_never_starts_after_earlier_failure(observation_cli, monkeypatch, failure_point):
    cli = observation_cli
    if failure_point == "reader-provenance":
        producer = read_receipt(cli.producer)
        producer["reader"]["sha256"] = "0"*64
        observer.save(cli.producer, producer)
        failure = "reader build executable changed"
        builds, sessions = [], []
    else:
        capture = observer.capture

        def capture_then_fail(*args):
            capture(*args)
            raise ValueError("first stock capture failure")

        monkeypatch.setattr(observer, "capture", capture_then_fail)
        failure = "first stock capture failure"
        builds = ["receiver", "retained_level0"]
        sessions = [("retained_level0", (0,))]
    with pytest.raises(ValueError, match=failure):
        observer.main([*cli.args, *cli.hosted, "--geometry-pair"])
    receipt = read_receipt(cli.output / "observation.json")
    assert receipt["status"] == "fail" and failure in receipt["failure"]
    assert receipt["geometry_pair"] == {"status": "not-started", "arms_started": 0}
    assert cli.builds == builds and cli.sessions == sessions
    assert not (cli.output / "literal").exists() and not (cli.output / "recipe").exists()


@pytest.mark.parametrize(("boundary", "operation", "arms_started"), [
    ("literal-staging", "stage receipt.json", 1),
    ("literal-install", "install receipt.json", 1),
    ("handoff", "check completed literal calibration", 1),
    ("enclosing-install", "install observation.json", 2),
], ids=["literal-staging", "literal-install", "handoff", "enclosing-install"])
def test_geometry_deadline_persists_failed_disposition(observation_cli, monkeypatch, capsys,
                                                       boundary, operation, arms_started):
    cli = observation_cli
    literal_path = cli.output / "literal" / "receipt.json"
    enclosing_path = cli.output / "observation.json"
    interrupted_path = enclosing_path if boundary == "enclosing-install" else literal_path
    original_stage = geometry.stage_receipt
    original_install = geometry.install_receipt
    original_verify = geometry.verify_calibration
    original_save_failure = geometry.save_failure

    def stage(staged, receipt):
        digest = original_stage(staged, receipt)
        if boundary == "literal-staging" and staged == literal_path.with_name(".receipt.json.pending"):
            assert receipt["status"] == "pass" and not literal_path.exists()
            cli.clock.now = geometry.ARM_SECONDS + 1
        return digest

    def install(staged, destination):
        original_install(staged, destination)
        if boundary.endswith("-install") and destination == interrupted_path and staged.suffix == ".pending":
            assert read_receipt(destination)["status"] == "pass"
            cli.clock.now = (geometry.ARM_SECONDS if boundary == "literal-install" else geometry.PAIR_SECONDS) + 1

    def verify(folder, expected, deadline=None):
        calibration = original_verify(folder, expected, deadline)
        if boundary == "handoff" and deadline.prefix == "geometry pair":
            cli.clock.now = geometry.PAIR_SECONDS + 1
        return calibration

    def save_failure(path, receipt):
        if path == interrupted_path:
            assert not path.exists(), "success must be absent before failure publication"
        original_save_failure(path, receipt)

    monkeypatch.setattr(geometry, "stage_receipt", stage)
    monkeypatch.setattr(geometry, "install_receipt", install)
    monkeypatch.setattr(geometry, "verify_calibration", verify)
    monkeypatch.setattr(geometry, "save_failure", save_failure)
    with pytest.raises(ValueError, match="deadline expired"):
        observer.main([*cli.args, *cli.hosted, "--geometry-pair"])

    receipt = read_receipt(enclosing_path)
    pair = receipt["geometry_pair"]
    literal = read_receipt(literal_path)
    assert receipt["status"] == pair["status"] == "fail"
    assert pair["failure"]["operation"] == operation and "deadline expired" in pair["failure"]["message"]
    assert pair["arms_started"] == pair["builds_started"] == pair["sessions_started"] == arms_started
    assert pair["frames_submitted"] == pair["frames_captured"] == pair["frames_checked"] == 4 * arms_started
    assert pair["capture_bytes"] == 97008 * arms_started
    assert (literal_path.parent / "producer_0_vertices.bin").stat().st_size == 1152
    assert not list(cli.output.rglob("*.pending")) and not list(cli.output.rglob("*.failed"))
    if boundary.startswith("literal-"):
        assert literal["status"] == "fail" and literal["failure"] == pair["failure"]
    else:
        assert literal["status"] == "pass"
    if arms_started == 1:
        assert cli.builds == ["receiver", "retained_level0", "literal"]
        assert [view for view, _ in cli.sessions] == ["retained_level0", "receiver", "literal"]
        assert not (cli.output / "recipe").exists()
    else:
        assert read_receipt(cli.output / "recipe" / "receipt.json")["status"] == "pass"
    timing = json.loads(capsys.readouterr().out)
    assert timing["geometry_pair_status"] == "fail" and timing["arms_started"] == arms_started
    assert timing["elapsed_seconds_including_terminal_publication"] == cli.clock.now


def test_geometry_cleanup_preserves_first_failure_and_completed_calibration(observation_cli, monkeypatch):
    cli = observation_cli
    simulated_compile = geometry.compile_package

    class HungCompiler:
        pid = 123

        def wait(self, *, timeout):
            raise observer.subprocess.TimeoutExpired("ordinary compiler", timeout)

        def poll(self):
            return None

        def kill(self):
            raise OSError("compiler cleanup failed")

    def launch(_argv, *, cwd, stdout, stderr):
        stdout.write("first compiler evidence\n")
        return HungCompiler()

    def refuse_taskkill(*_args, **_kwargs):
        raise OSError("compiler tree cleanup failed")

    def compile_arm(folder, deadline, cleanup, record):
        if folder.name == "literal":
            return simulated_compile(folder, deadline, cleanup, record)
        return cli.original_arm_compile(folder, deadline, cleanup, record)

    monkeypatch.setattr(geometry, "compile_package", compile_arm)
    monkeypatch.setattr(geometry, "subprocess", SimpleNamespace(Popen=launch, run=refuse_taskkill,
                                                               STDOUT=observer.subprocess.STDOUT))
    with pytest.raises(observer.subprocess.TimeoutExpired, match="ordinary compiler"):
        observer.main([*cli.args, *cli.hosted, "--geometry-pair"])
    receipt = read_receipt(cli.output / "observation.json")
    pair = receipt["geometry_pair"]
    literal_path = cli.output / "literal" / "receipt.json"
    recipe_path = cli.output / "recipe" / "receipt.json"
    recipe = read_receipt(recipe_path)
    assert receipt["status"] == pair["status"] == recipe["status"] == "fail"
    assert read_receipt(literal_path)["status"] == "pass"
    assert pair["calibration_sha256"] == observer.sha(literal_path.read_bytes())
    assert pair["arms_started"] == pair["builds_started"] == 2
    assert pair["sessions_started"] == 1 and pair["frames_captured"] == 4
    assert recipe["failure"] == pair["failure"]
    assert pair["failure"]["operation"] == "finish ordinary compiler"
    assert "ordinary compiler" in receipt["failure"] and "cleanup" not in receipt["failure"]
    assert any("compiler cleanup failed" in message for message in recipe["secondary_errors"])
    assert (recipe_path.parent / "compiler.log").read_text() == "first compiler evidence\n"
