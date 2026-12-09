"""Portable witnesses for NW-51 handoff identity and resumable admission.

These are deliberately private synthetic records, not hardware evidence.
"""
import json
from pathlib import Path
import subprocess
import sys
import uuid

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tools/nw01"))

import nw51_bundle as bundle
import nw51_collect as collect
import nw51_host as host
from evidence_checks import (
    assert_repro_binding, measured_release_components, release_identity,
    source_llvm_member_hashes, source_manifest,
)


def private_git(path):
    path.mkdir()
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    subprocess.run(["git", "-C", str(path), "config", "user.name", "NW51 fixture"], check=True)
    subprocess.run(["git", "-C", str(path), "config", "user.email", "fixture@example.invalid"], check=True)


def commit(path):
    subprocess.run(["git", "-C", str(path), "add", "--all"], check=True)
    subprocess.run(["git", "-C", str(path), "commit", "-qm", "private synthetic inputs"], check=True)
    return bundle.git_text(path, "rev-parse", "HEAD")


def put(path, data=b"private fixture"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def identity(source="a" * 40, tree="b" * 40):
    return {"format": "nw51-qualification-v1", "repository": "Bateriusz/nodewerk",
            "pr": 169, "source": source, "tree": tree, "base": "c" * 40,
            "head": "d" * 40, "run": 1, "attempt": 1}


def test_nw51_closed_bundle_and_external_receipt(tmp_path):
    root = tmp_path / "bundle"
    for rel in bundle.FILES:
        put(root / rel, rel.encode())
    ident = identity()
    manifest = {"identity": ident, "files": {rel: bundle.file_id(root / rel) for rel in bundle.FILES}}
    bundle.write(root / "bundle-manifest.json", manifest)
    receipt = {"identity": ident, "sha256": "e" * 64, "artifact_id": 42,
               "artifact_name": "nw51-qualification-" + ident["source"]}
    assert bundle.verify_bundle(root, receipt) == ident
    with pytest.raises(ValueError, match="External receipt"):
        bundle.verify_bundle(root, {**receipt, "identity": {**ident, "attempt": 2}})
    extra = root / "extra.dll"
    put(extra)
    with pytest.raises(ValueError, match="Missing or unexpected"):
        bundle.verify_bundle(root, receipt)
    extra.unlink()
    arm = root / "arms/msvc-ltcg/b/nw_empty_player.exe"
    arm.write_bytes(b"swapped arm bytes")
    with pytest.raises(ValueError, match="member identity mismatch"):
        bundle.verify_bundle(root, receipt)
    arm.unlink()
    with pytest.raises(ValueError, match="Missing or unexpected"):
        bundle.verify_bundle(root, receipt)


def test_nw51_real_git_snapshot_and_foreign_tree_rejection(tmp_path, monkeypatch):
    src = tmp_path / "original"
    private_git(src)
    put(src / "original.txt", b"parent\n")
    parent = commit(src)
    put(src / "original.txt", b"current\n")
    for rel in bundle.MEASUREMENTS:
        put(src / rel, rel.encode())
    comparator = {"elements_u32": [1], "output_sha256": "a" * 64}
    bundle.write(src / bundle.COMPUTE_EXPECTATION, comparator)
    for name in ("run-nw51.ps1", "nw51_bundle.py"):
        put(src / "tools/nw01" / name, name.encode())
    # Real external Git link: retain tree identity but do not transfer the
    # submodule's history, credentials or execute its contents.
    subprocess.run(["git", "-C", str(src), "add", "--all"], check=True)
    subprocess.run(["git", "-C", str(src), "update-index", "--add", "--cacheinfo",
                    "160000," + "f" * 40 + ",references/external"], check=True)
    subprocess.run(["git", "-C", str(src), "commit", "-qm", "private tree with external gitlink"], check=True)
    head = bundle.git_text(src, "rev-parse", "HEAD")
    tree = bundle.git_text(src, "rev-parse", "HEAD^{tree}")
    revision = bundle.git_text(src, "commit-tree", tree, "-p", parent, "-p", head, "-m", "private merge")
    bundle.git(src, "checkout", "--detach", revision)
    candidate = {**identity(revision, tree), "base": parent, "head": head}
    assert "160000 commit " in bundle.git_text(src, "ls-tree", "-r", revision)
    event_path = tmp_path / "event.json"
    pr = {"number": 169, "head": {"repo": {"full_name": "Bateriusz/nodewerk"},
          "ref": "dot/nw166-unified-toolchain", "sha": head}, "base": {"ref": "main", "sha": parent}}
    bundle.write(event_path, {"pull_request": pr})
    for key, value in {"PLAN": json.dumps({"revision": revision, "tree": tree, "groups": {"core": True}}),
                       "GITHUB_EVENT_PATH": str(event_path), "GITHUB_REPOSITORY": "Bateriusz/nodewerk",
                       "GITHUB_EVENT_NAME": "pull_request", "GITHUB_REF": "refs/pull/169/merge",
                       "GITHUB_RUN_ID": "1", "GITHUB_RUN_ATTEMPT": "1"}.items():
        monkeypatch.setenv(key, value)
    assert bundle.identity_from_ci(src) == candidate
    pr["head"]["repo"]["full_name"] = "foreign/nodewerk"
    bundle.write(event_path, {"pull_request": pr})
    with pytest.raises(ValueError, match="scoped to the owner PR"):
        bundle.identity_from_ci(src)
    staged = tmp_path / "stage"
    staged.mkdir()
    for rel in bundle.MEASUREMENTS:
        put(staged / "measurements" / rel, (src / rel).read_bytes())
    for name in ("run-nw51.ps1", "nw51_bundle.py"):
        put(staged / name, bundle.git(src, "show", revision + ":tools/nw01/" + name))
    bundle.pack_source(src, revision, staged / "source.pack")
    restored = tmp_path / "restored"
    bundle.restore_source(staged, restored, candidate)
    assert bundle.git_text(restored, "rev-parse", "HEAD") == revision
    assert bundle.git_text(restored, "rev-parse", "HEAD^{tree}") == tree
    assert (restored / "original.txt").read_bytes() == b"current\n"
    assert bundle.git_text(restored, "remote") == ""
    assert bundle.git_text(restored, "rev-parse", "--is-shallow-repository") == "true"
    assert bundle.git_text(restored, "rev-list", "HEAD") == revision
    assert parent != revision
    with pytest.raises(ValueError, match="does not match staged tree"):
        bundle.restore_source(staged, tmp_path / "foreign-tree", {**candidate, "tree": "0" * 40})
    with pytest.raises(ValueError, match="merge parents"):
        bundle.restore_source(staged, tmp_path / "foreign-parents", {**candidate, "head": "0" * 40})
    # Re-sealing both changed comparator values must not supersede Git.
    bundle.write(staged / "measurements" / bundle.COMPUTE_EXPECTATION,
                 {"elements_u32": [2], "output_sha256": "b" * 64})
    with pytest.raises(ValueError, match="Compute comparator differs"):
        bundle.restore_source(staged, tmp_path / "foreign-comparator", candidate)
    bundle.write(staged / "measurements" / bundle.COMPUTE_EXPECTATION, comparator)
    assert (restored / bundle.COMPUTE_EXPECTATION).read_bytes() == (src / bundle.COMPUTE_EXPECTATION).read_bytes()
    put(staged / "run-nw51.ps1", b"foreign script")
    with pytest.raises(ValueError, match="differ from Git source"):
        bundle.restore_source(staged, tmp_path / "foreign-script", candidate)


def test_nw51_measured_admission_does_not_certify_ledgers(tmp_path):
    src = tmp_path / "source"
    private_git(src)
    for rel in ("benchmarks/toolchain-manifest.v1.json", "tools/nw01/toolchain-sources.json"):
        put(src / rel, (ROOT / rel).read_bytes())
    revision = commit(src)
    source = source_manifest(src, revision)
    for toolchain in bundle.BUILDS:
        pin = release_identity(source, toolchain)
        tool_identity = {**pin, "compiler_sha256": "1" * 64, "linker_sha256": "2" * 64}
        if toolchain == "clang-cl-lld":
            tool_identity.update(source_llvm_member_hashes(src, revision))
        ledgers, artifacts = [], []
        for fixture, name in bundle.FIXTURES.items():
            digest = bundle.hashlib.sha256(name.encode()).hexdigest()
            ledgers.append({"fixture_id": fixture, "toolchain_id": toolchain, "build_profile": "release",
                            "compiler_version": pin["compiler_version"], "linker_version": pin["linker_version"],
                            "verification_status": "unverified",
                            "distributed_components": [{"category": "executable", "name": name,
                                                        "sha256": digest, "size_bytes": 123}]})
            artifacts.append({"fixture_id": fixture, "artifact_name": name, "hash_match": True,
                              "sha256_a": digest, "sha256_b": digest, "size_bytes_a": 123, "size_bytes_b": 123})
        report = {"verification_status": "verified", "all_artifacts_match": True,
                  "build_profile": "release", "missing_files": [], "source_commit": revision,
                  "build_identity_a": tool_identity, "build_identity_b": tool_identity, "artifacts": artifacts}
        before = json.dumps(ledgers)
        assert set(measured_release_components(src, report, ledgers, source, toolchain, revision)) == set(bundle.FIXTURES)
        assert json.dumps(ledgers) == before
        with pytest.raises(ValueError, match="complete verified release ledgers"):
            assert_repro_binding(src, report, ledgers, source, toolchain, revision)
        with pytest.raises(ValueError, match="exact-source"):
            measured_release_components(src, {**report, "source_commit": "0" * 40}, ledgers, source, toolchain, revision)
        with pytest.raises(ValueError, match="Duplicate"):
            measured_release_components(src, report, ledgers + [ledgers[0]], source, toolchain, revision)
        broken = [{**artifacts[0], "size_bytes_b": 124}, *artifacts[1:]]
        with pytest.raises(ValueError, match="Stale reproducibility A/B bytes"):
            measured_release_components(src, {**report, "artifacts": broken}, ledgers, source, toolchain, revision)
        if toolchain == "clang-cl-lld":
            wrong = {**tool_identity, "compiler_sha256": "0" * 64}
            with pytest.raises(ValueError, match="LLVM member digest"):
                measured_release_components(src, {**report, "build_identity_a": wrong,
                                                    "build_identity_b": wrong}, ledgers, source, toolchain, revision)


def test_nw51_stage_state_rejects_foreign_tampered_failed_attempt(tmp_path, monkeypatch):
    work = tmp_path / "work"
    attempt = work / "attempts" / str(uuid.uuid4())
    attempt.mkdir(parents=True)
    campaign = {"campaign_id": str(uuid.uuid4()), "host_identity": {"driver": "test"},
                "receipt": {"identity": identity()}}
    bundle.write(attempt / "host.json", {"identity": campaign["host_identity"]})
    put(attempt / "validation.json")
    collect.seal_stage(work, "stage1", campaign, attempt)
    assert collect.load_stage(work, "stage1", campaign) == attempt
    with pytest.raises(ValueError, match="Foreign or failed"):
        collect.load_stage(work, "stage1", {**campaign, "host_identity": {"driver": "different"}})
    put(attempt / "validation.json", b"changed")
    with pytest.raises(ValueError, match="hash/size"):
        collect.load_stage(work, "stage1", campaign)
    put(attempt / "validation.json")
    # Internally consistent hashes are not semantic evidence. Exercise the
    # production reconciliation helpers under the same existing test node.
    deploy = tmp_path / "bundle"
    toolchain = "clang-cl-lld"
    runs, recorded = [], {}
    for fixture, exe in bundle.FIXTURES.items():
        path = deploy / "arms" / toolchain / "a" / exe
        put(path, exe.encode())
        metrics = {"gpu_time_ms": 1.25}
        runs.append({"fixture_id": fixture, "metrics": metrics})
        stem = {"empty_player": "empty-player", "clear_present": "clear-present",
                "compute_shader": "compute-fixture"}[fixture]
        name = f"{stem}-clang-cl-release.json"
        actual = bundle.file_id(path)
        recorded[fixture] = {"ledger": name, "sha256": actual["sha256"],
                             "total_distributed_bytes": actual["bytes"]}
        bundle.write(tmp_path / "benchmarks/ledgers" / name,
                     {"fixture_id": fixture, "toolchain_id": toolchain,
                      "total_distributed_bytes": actual["bytes"],
                      "runtime_metrics": collect.extract_runtime_metrics_by_fixture({"fixture_runs": runs})[fixture]})
    validation = {"fixture_runs": runs}
    recording = {"recorded_fixtures": recorded}
    collect.reconcile_recorded_ledgers(tmp_path, deploy, toolchain, recording, validation)
    runs[1]["metrics"]["gpu_time_ms"] = 2.5
    with pytest.raises(ValueError, match="ledger differs from raw"):
        collect.reconcile_recorded_ledgers(tmp_path, deploy, toolchain, recording, validation)
    # Re-derive benchmark projection using the shared production code, with
    # only provenance supplied at the already-tested source/ledger boundary.
    import verify_nw01
    from unittest.mock import patch
    manifest = json.loads((ROOT / "benchmarks/toolchain-manifest.v1.json").read_text())
    bundle.write(tmp_path / "benchmarks/toolchain-manifest.v1.json", manifest)
    selected = manifest["selected_toolchain"]["toolchain_id"]
    binary_dir = deploy / "arms" / selected / "a"
    for exe in bundle.FIXTURES.values():
        put(binary_dir / exe, exe.encode())
    provenance = {"toolchain_id": selected, "source": "recorded_ledger_artifact_hash",
                  "artifact_sha256": {f: bundle.file_id(binary_dir / n)["sha256"]
                                      for f, n in bundle.FIXTURES.items()}}
    measured_host = {"gpu_model": host.GPU["representative_model"], "cpu_model": "Intel(R) Core(TM) i7-13700K",
                "os_build": "10.0.26100.1234", "nvidia_driver_version": "610.88",
                "wddm_driver_version": "32.0.16.1088", "refresh_hz": 60}
    meta = {**measured_host, "gpu_architecture": host.GPU["architecture"],
            "windows_power_plan": "observed scheme", "nvidia_power_management_mode": "Adaptive",
            "pci_express_link_state_power_management": "AC=Off"}
    drs = {exe: {"power": {"value": 0}, "shader_disk_cache": {"value": 1}}
           for exe in bundle.FIXTURES.values()}
    bundle.write(attempt / "benchmark-environment-after.json", {"metadata": meta, "nvidia_drs": drs})
    meta = {**meta, "driver_shader_cache_state": "warm_primed", "os_file_cache_state": "warm"}
    bundle.write(attempt / "benchmark-environment.json", {"metadata": meta, "nvidia_drs": drs})
    # This focused witness need not claim a complete physical benchmark.
    observed = {"fixture_runs": [
        {"fixture_id": f, "stdout": "", "metrics": {"gpu_time_ms": 1.25},
         "execution_status": "passed", "exit_code": 0, "d3d12_validation_clean": True}
        for f in bundle.FIXTURES]}
    with patch.object(verify_nw01, "resolve_artifact_provenance", return_value=provenance):
        record = verify_nw01.derive_benchmark_result(tmp_path, binary_dir, observed,
                    hardware_tier="rtx_50_series_desktop", system_environment=meta)
        collect.reconcile_benchmark_record(tmp_path, binary_dir, attempt, record, observed, measured_host)
        record["fixture_results"][0]["gpu_time_ms"] = 9.0
        with pytest.raises(ValueError, match="Benchmark record differs"):
            collect.reconcile_benchmark_record(tmp_path, binary_dir, attempt, record, observed, measured_host)
    modules = ["C:/Windows/System32/D3D12Core.dll"]
    evidence = {"observed_loaded_modules": modules, **collect.classify_loaded_module_evidence(modules)}
    record = {"offline_shader_execution_evidence": evidence}
    # Use the actual emitted-line grammar (not a fabricated classification).
    raw = [{"stdout": "NW_LOADED_MODULE=" + modules[0] + "\n"}]
    collect.reconcile_clean_modules(record, raw)
    raw[0]["stdout"] += "NW_LOADED_MODULE=C:/foreign/dxcompiler.dll\n"
    with pytest.raises(ValueError, match="raw module classification mismatch"):
        collect.reconcile_clean_modules(record, raw)
    evidence.update(observed_loaded_modules=modules + ["C:/foreign/dxcompiler.dll"],
                    runtime_dxcompiler_loaded=True)
    with pytest.raises(ValueError, match="raw module classification mismatch"):
        collect.reconcile_clean_modules(record, raw)
    # Actual shared execution function with synthetic child output, real
    # staged files and task-local receipts. This tests binding, not hardware.
    binding_work = tmp_path / "bound-work"
    binding_attempt = binding_work / "attempts" / str(uuid.uuid4())
    binding_attempt.mkdir(parents=True)
    binding_campaign = {"campaign_id": str(uuid.uuid4()),
                        "host_identity": measured_host,
                        "receipt": {"identity": identity(), "artifact_id": 42, "sha256": "e" * 64}}
    bundle.write(binding_attempt / "host.json", {"identity": measured_host})
    staged = tmp_path / "bound-bundle"
    members = {}
    for compiler in bundle.BUILDS:
        for fixture, exe in bundle.FIXTURES.items():
            member = f"arms/{compiler}/a/{exe}"
            put(staged / member, (compiler + "/" + exe).encode())
            members[member] = bundle.file_id(staged / member)
    bundle.write(staged / "bundle-manifest.json", {"files": members})
    expected = verify_nw01.load_compute_expected_output(ROOT)

    import hardware_evidence_host
    monkeypatch.setattr(hardware_evidence_host, "_windows_code_pages", lambda: ("cp852", "cp1250"))
    missing_layer = False
    silent_fixture = None

    def fake_child(argv, **kwargs):
        assert not kwargs.get("text")
        exe = Path(argv[0]).name
        if exe == bundle.FIXTURES["empty_player"] or exe == silent_fixture:
            return subprocess.CompletedProcess(argv, 0, stdout=b"", stderr=b"")
        if missing_layer:
            # Release fixtures only print this diagnostic when requested.
            err = b"[NW-DIAG][exit_code=26][name=DebugLayerUnavailable] Graphics Tools required\r\n" if "--diagnostics" in argv else b""
            return subprocess.CompletedProcess(argv, 26, stdout=b"", stderr=err)
        raw = ("NW_STARTUP_MS=1.25\n"
               f"NW_VENDOR_ID={host.GPU['vendor_id']}\n"
               f"NW_DEVICE_ID={host.GPU['device_id']}\n"
               f"NW_ADAPTER_DESCRIPTION={host.GPU['representative_model']}\n"
               "NW_LOADED_MODULE=C:/Windows/System32/D3D12Core.dll\n"
               "NW_LOADED_MODULE=C:/\u0142/fixture.exe\n")
        if exe == bundle.FIXTURES["compute_shader"]:
            raw += f"NW_READBACK_ELEMENT_COUNT={expected['element_count']}\n"
            raw += "NW_READBACK_U32=" + ",".join(f"{n:08x}" for n in expected["elements_u32"]) + "\n"
        return subprocess.CompletedProcess(argv, 0, stdout=raw.replace("\n", "\r\n").encode("cp852"), stderr=b"")

    def observe(compiler, role, *, diagnostics=False):
        with patch.object(verify_nw01.subprocess, "run", side_effect=fake_child):
            return verify_nw01.execute_release_fixture_validation(
                ROOT, staged / "arms" / compiler / "a", force_diagnostics=diagnostics,
                execution_observer=collect.ExecutionObserver(
                    staged, binding_campaign, binding_attempt, compiler, role))
    selected = "clang-cl-lld"
    prime = observe(selected, "warm-prime")
    foreign = observe("msvc-ltcg", "validation")
    same_arm_wrong_role = observe(selected, "validation")
    assert prime["passed"] and foreign["passed"] and same_arm_wrong_role["passed"]
    assert prime["fixture_runs"][0]["stdout_sha256"] == foreign["fixture_runs"][0]["stdout_sha256"]
    collect.validate_execution(ROOT, prime, measured_host)
    empty = prime["fixture_runs"][0]
    assert empty["stdout"] == "" and empty["stdout_sha256"] is None and empty["metrics"] == {}
    assert "C:/\u0142/fixture.exe" in prime["fixture_runs"][1]["observed_loaded_modules"]
    # The same silent release observation must be accepted in CleanSystem.
    for row in prime["fixture_runs"]:
        collect.validate_clean_observation({**row, "stderr_tail": None}, row["stdout"], row["stderr"])
    for fixture in ("clear_present", "compute_shader"):
        silent_fixture = bundle.FIXTURES[fixture]
        missing_output = observe(selected, "validation")
        with pytest.raises(ValueError):
            collect.validate_execution(ROOT, missing_output, measured_host)
        row = next(item for item in missing_output["fixture_runs"] if item["fixture_id"] == fixture)
        with pytest.raises(ValueError, match="CleanSystem raw observation mismatch"):
            collect.validate_clean_observation({**row, "stderr_tail": None}, "", "")
    silent_fixture = None
    missing_layer = True
    with pytest.raises(ValueError, match="Unexpected actual fixture path or arguments"):
        observe(selected, "missing-debug-layer")
    negative = observe(selected, "missing-debug-layer", diagnostics=True)
    collect.validate_bound_report(staged, binding_campaign, binding_attempt, selected, "missing-debug-layer", negative)
    collect.validate_debug_absent(negative)
    assert all("--diagnostics" in row["nw51_execution"]["arguments"] for row in negative["fixture_runs"])
    missing_layer = False
    # Resume in a different extracted temporary directory. Historical launch
    # paths are checked against the historical report, not this new path.
    relocated = staged.rename(tmp_path / "relocated-bundle")
    path = binding_attempt / "selected-warm-prime.json"
    bundle.write(path, prime)
    collect.seal_stage(binding_work, "stage1", binding_campaign, binding_attempt)
    assert collect.load_stage(binding_work, "stage1", binding_campaign) == binding_attempt
    collect.validate_bound_report(relocated, binding_campaign, binding_attempt,
                                  selected, "warm-prime", bundle.read(path))
    for swapped in (foreign, same_arm_wrong_role):
        bundle.write(path, swapped)
        collect.seal_stage(binding_work, "stage1", binding_campaign, binding_attempt)
        assert collect.load_stage(binding_work, "stage1", binding_campaign) == binding_attempt
        with pytest.raises(ValueError, match="Raw execution binding"):
            collect.validate_bound_report(relocated, binding_campaign, binding_attempt,
                                          selected, "warm-prime", bundle.read(path))
    with pytest.raises(ValueError, match="Raw execution binding"):
        collect.validate_bound_report(relocated, {**binding_campaign, "campaign_id": str(uuid.uuid4())},
                                      binding_attempt, selected, "warm-prime", prime)
    with pytest.raises(ValueError, match="Raw execution binding"):
        collect.validate_bound_report(relocated, binding_campaign, binding_attempt.with_name(str(uuid.uuid4())),
                                      selected, "warm-prime", prime)
    with pytest.raises(ValueError, match="directory differs"):
        collect.validate_bound_report(relocated, binding_campaign, binding_attempt, selected,
                                      "warm-prime", {**prime, "binary_dir": foreign["binary_dir"]})
    # CleanSystem schema stays unchanged: receipts are captured alongside its
    # native reports, and raw bytes/role/identity are rechecked on resume.
    clean = collect.ExecutionObserver(relocated, binding_campaign, binding_attempt, selected, "clean")
    raw_rows = []
    for row in prime["fixture_runs"]:
        fixture = row["fixture_id"]
        exe = relocated / "arms" / selected / "a" / bundle.FIXTURES[fixture]
        argv = [str(exe), *collect.fixture_arguments("clean", fixture)]
        clean.before(fixture, exe, argv)
        clean.after(fixture, exe, argv, row["exit_code"], row["stdout"], row["stderr"])
        raw_rows.append({k: row[k] for k in ("fixture_id", "executable", "exit_code", "stdout", "stderr",
                                             "stdout_sha256", "stderr_sha256")})
    bindings = bundle.read(binding_attempt / "clean-execution-bindings.json")
    collect.reconcile_execution_bindings(relocated, binding_campaign, binding_attempt,
                                         selected, "clean", raw_rows, bindings=bindings)
    bindings["clear_present"] = foreign["fixture_runs"][1]["nw51_execution"]
    with pytest.raises(ValueError, match="Raw execution binding"):
        collect.reconcile_execution_bindings(relocated, binding_campaign, binding_attempt,
                                             selected, "clean", raw_rows, bindings=bindings)
    put(attempt / "failure.json")
    with pytest.raises(ValueError, match="inventory"):
        collect.load_stage(work, "stage1", campaign)


def test_nw51_missing_debug_layer_must_be_actual_typed_negative(tmp_path, monkeypatch):
    gpu = host.GPU
    xml = f"""<nvidia_smi_log><driver_version>610.88</driver_version><gpu>
      <product_name>{gpu['representative_model']}</product_name>
      <uuid>GPU-01234567-1234-1234-1234-123456789abc</uuid>
      <pci><pci_bus_id>00000000:01:00.0</pci_bus_id>
      <pci_device_id>0x{gpu['device_id']:04X}{gpu['vendor_id']:04X}</pci_device_id>
      <pci_sub_system_id>0x123410DE</pci_sub_system_id></pci>
      <gpu_virtualization_mode><virtualization_mode>None</virtualization_mode></gpu_virtualization_mode>
      </gpu></nvidia_smi_log>"""
    video = {"Name": gpu["representative_model"],
             "PNPDeviceID": f"PCI\\VEN_{gpu['vendor_id']:04X}&DEV_{gpu['device_id']:04X}&SUBSYS_123410DE&REV_A1",
             "DriverVersion": "32.0.16.1088", "CurrentRefreshRate": 60}
    adapter, _ = host.reconcile_nvidia_identity(xml, [video])
    assert adapter["subsystem_id"] == 0x123410DE and adapter["gpu_virtualization_mode"] == "None"
    for altered in (xml.replace(">None<", ">Passthrough<"),
                    xml.replace("<virtualization_mode>None</virtualization_mode>", "")):
        with pytest.raises(ValueError, match="virtualization"):
            host.reconcile_nvidia_identity(altered, [video])
    for changed in ({**video, "DriverVersion": "32.0.15.9999"},
                    {**video, "PNPDeviceID": video["PNPDeviceID"].replace("123410DE", "432110DE")}):
        with pytest.raises(ValueError, match="Display controller"):
            host.reconcile_nvidia_identity(xml, [changed])
    with pytest.raises(ValueError, match="Ambiguous"):
        host.reconcile_nvidia_identity(xml, [video, video])
    # Exercise the historical V4/profile fallback with the actual shared
    # binding code and a synthetic NVAPI transport (no native GPU claim).
    from unittest.mock import Mock, patch
    from types import SimpleNamespace
    import validation_gpu_telemetry as telemetry
    monkeypatch.setenv("SystemRoot", str(tmp_path))
    deploy = tmp_path / "deploy"
    executables = [deploy / exe for exe in bundle.FIXTURES.values()]
    calls = []
    fail_status = None

    def set_handle(pointer, value):
        pointer._obj.value = value
        return 0

    def find_app(session, path, profile, application):
        assert application._obj.version >> 16 == 4
        return set_handle(profile, 30) if Path(path).name == executables[0].name else -166

    def get_setting(session, profile, setting_id, setting):
        calls.append((profile.value, setting_id))
        if fail_status is not None:
            return fail_status
        if profile.value == 20 and setting_id == 0x1057EB71:
            setting._obj.setting_id = setting_id
            setting._obj.value_type = 0
            setting._obj.location = 2
            setting._obj.current[0] = 2
            return 0
        return -160

    def defaults(setting_id, count, values):
        assert setting_id == 0x00198FFF
        values._obj.value_type = 0
        values._obj.default[0] = 1
        return 0

    operations = {
        0x0150E828: lambda: 0,
        0x0694D52E: lambda pointer: set_handle(pointer, 1),
        0xDAD9CFF8: lambda session: 0,
        0x375DBD6B: lambda session: 0,
        0x617BFF9F: lambda session, pointer: set_handle(pointer, 10),
        0xDA8466A0: lambda session, pointer: set_handle(pointer, 20),
        0xEEE566B2: find_app, 0x73BF8338: get_setting, 0x2EC39F90: defaults,
    }
    library = SimpleNamespace(nvapi_QueryInterface=Mock(side_effect=lambda ident: ident))
    with patch.object(telemetry.ctypes, "CDLL", return_value=library), patch.object(
            telemetry.ctypes, "CFUNCTYPE", side_effect=lambda *types: lambda address: operations[address]):
        actual = host.nvidia_settings(executables)
        assert all(row == {"power": {"value": 2, "location": 2},
                           "shader_disk_cache": {"value": 1, "location": 3}} for row in actual.values())
        assert calls[:3] == [(30, 0x1057EB71), (10, 0x1057EB71), (20, 0x1057EB71)]
        assert (30, 0x00198FFF) in calls and (20, 0x00198FFF) in calls
        fail_status = -1
        with pytest.raises(ValueError, match="profile query returned -1"):
            host.nvidia_settings(executables)
    # Before Graphics Tools is changed, actual SDK absence and DRS failure
    # remain blocking; a missing debug layer alone is permissible here.
    checks = {"windows_sdk_absent": True, "d3d12_debug_layer_absent": True}
    path = tmp_path / "preflight.json"
    with patch.object(collect, "system32", return_value=tmp_path), patch.object(
            collect, "probe_sdk_absence", return_value=checks), patch.object(
            collect, "benchmark_environment", return_value=({"gpu_model": "observed"}, actual)) as probe:
        assert collect.validation_preflight(deploy, {}, path) == checks
        assert bundle.read(path)["nvidia_drs"] == actual
        checks["windows_sdk_absent"] = False
        probe.reset_mock()
        with pytest.raises(ValueError, match="windows_sdk_absent"):
            collect.validation_preflight(deploy, {}, path)
        probe.assert_not_called()
        checks["windows_sdk_absent"] = True
        probe.side_effect = ValueError("unmeasured driver setting")
        with pytest.raises(ValueError, match="unmeasured driver setting"):
            collect.validation_preflight(deploy, {}, path)
    runs = [
        {"fixture_id": "empty_player", "exit_code": 0, "stdout": "", "stderr": ""},
        *({"fixture_id": fixture, "exit_code": 26, "stdout": "",
           "stderr": "DebugLayerUnavailable: Graphics Tools required"}
          for fixture in ("clear_present", "compute_shader"))
    ]
    collect.validate_debug_absent({"passed": False, "fixture_runs": runs})
    for code in (0, 1, None):
        invalid = [runs[0], {**runs[1], "exit_code": code}, runs[2]]
        with pytest.raises(ValueError, match="DebugLayerUnavailable"):
            collect.validate_debug_absent({"passed": False, "fixture_runs": invalid})
    with pytest.raises(ValueError, match="Missing-layer negative"):
        collect.validate_debug_absent({"passed": True, "fixture_runs": runs})
