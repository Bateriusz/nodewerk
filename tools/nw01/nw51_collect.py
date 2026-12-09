#!/usr/bin/env python3
"""Resumable, two-role NW-51 qualification using the reviewed repository verifiers."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import uuid
from datetime import datetime, timezone

from nw51_bundle import (
    BUILDS, FIXTURES, HOSTED, LEDGERS, MEASUREMENTS, file_id, inventory, read, require, write,
)
from nw51_host import GPU, benchmark_environment, physical_host
from evidence_checks import assert_evidence_tree, assert_source_pins, source_head
from size_ledger import generate_size_comparison_report, record_release_ledgers
from schema_validator import validate_file_against_schema
from verify_nw01 import (
    capture_benchmark_result, derive_benchmark_result, classify_loaded_module_evidence,
    execute_release_fixture_validation,
    extract_runtime_metrics_by_fixture, load_compute_expected_output,
    parse_fixture_metrics, parse_loaded_modules, parse_observed_compute_readback,
    parse_validation_evidence, probe_sdk_absence,
    reconcile_fixture_adapter_descriptions, resolve_artifact_provenance,
    run_clean_system_mode,
)

PHYSICAL_REPORT = "benchmarks/hardware/rtx-50-series-baseline.json"
CLEAN_REPORT = "benchmarks/clean-system/clean-system-validation.json"
DERIVED = ("benchmarks/toolchain-manifest.v1.json", *LEDGERS, PHYSICAL_REPORT)


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def selected_dir(bundle, selected):
    return bundle / "arms" / selected / "a"


def system32():
    return Path(os.environ["SystemRoot"]) / "System32"


def execution_context(campaign_data, out, toolchain, role):
    require(toolchain in BUILDS and role in
            ("validation", "warm-prime", "benchmark", "missing-debug-layer", "clean"),
            "Unknown physical execution role")
    return {"campaign_id": campaign_data["campaign_id"], "receipt": campaign_data["receipt"],
            "stage_attempt": out.name, "toolchain": toolchain, "arm": "a", "role": role}


def observation_digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest() if text else None


def fixture_arguments(role, fixture):
    if role == "clean":
        args = ["--no-validation", "--emit-benchmark-metrics", "--emit-loaded-modules"]
        if fixture == "compute_shader":
            args.append("--emit-readback-values")
        return args
    args = {
        "empty_player": ["--no-validation"],
        "clear_present": ["--validation", "--frames", "2"],
        "compute_shader": ["--validation", "--emit-readback-values"],
    }[fixture]
    args += ["--emit-benchmark-metrics", "--emit-loaded-modules"]
    if role == "missing-debug-layer":
        args.append("--diagnostics")
    return args


def execution_member(context, fixture):
    return "arms/" + context["toolchain"] + "/" + context["arm"] + "/" + FIXTURES[fixture]


def staged_execution_identity(bundle, context, fixture):
    member = execution_member(context, fixture)
    identity = read(bundle / "bundle-manifest.json")["files"][member]
    require(file_id(bundle / member) == identity, "Staged execution bytes differ from sealed member")
    return identity


class ExecutionObserver:
    """Observe the actual resolved native child, never substitute its result."""
    def __init__(self, bundle, campaign_data, out, toolchain, role):
        self.bundle = bundle
        self.out = out
        self.context = execution_context(campaign_data, out, toolchain, role)
        self.pending = {}
        self.completed = {}

    def before(self, fixture, exe_path, argv):
        require(fixture not in self.pending and fixture not in self.completed,
                "Duplicate execution observation")
        member = execution_member(self.context, fixture)
        expected = self.bundle / member
        require(exe_path.resolve() == expected.resolve()
                and argv == [str(exe_path), *fixture_arguments(self.context["role"], fixture)],
                "Unexpected actual fixture path or arguments")
        actual = file_id(exe_path)
        require(actual == staged_execution_identity(self.bundle, self.context, fixture),
                "Actual fixture differs from sealed execution arm")
        self.pending[fixture] = {"context": self.context, "fixture_id": fixture,
                                 "launch_path": str(exe_path), "arguments": argv[1:],
                                 "file_before": actual}

    def after(self, fixture, exe_path, argv, exit_code, stdout, stderr):
        row = self.pending.pop(fixture)
        require(str(exe_path) == row["launch_path"] and argv == [str(exe_path), *row["arguments"]],
                "Actual fixture command changed during execution")
        actual = file_id(exe_path)
        require(actual == row["file_before"] == staged_execution_identity(self.bundle, self.context, fixture),
                "Executed fixture bytes changed during observation")
        row.update(file_after=actual, exit_code=exit_code,
                   stdout_sha256=observation_digest(stdout), stderr_sha256=observation_digest(stderr))
        self.completed[fixture] = row
        # The existing CleanSystem schema cannot carry task-local fields.
        # Preserve its native receipts separately, immediately after each child.
        if self.context["role"] == "clean":
            write(self.out / "clean-execution-bindings.json", self.completed)
        return row


def reconcile_execution_bindings(bundle, campaign_data, out, toolchain, role, runs, *,
                                 binary_dir=None, bindings=None):
    """Match raw observations to their recorded launch, not today's temporary path."""
    context = execution_context(campaign_data, out, toolchain, role)
    require(len(runs) == len(FIXTURES) and {row["fixture_id"] for row in runs} == set(FIXTURES),
            "Incomplete bound execution observations")
    if bindings is not None:
        require(set(bindings) == set(FIXTURES), "Incomplete CleanSystem execution bindings")
    for run in runs:
        fixture = run["fixture_id"]
        binding = bindings.get(fixture) if bindings is not None else run.get("nw51_execution")
        actual = staged_execution_identity(bundle, context, fixture)
        require(isinstance(binding, dict)
                and binding.get("context") == context and binding.get("fixture_id") == fixture
                and binding.get("file_before") == actual == binding.get("file_after")
                and binding.get("arguments") == fixture_arguments(role, fixture)
                and run["executable"] == FIXTURES[fixture]
                and binding.get("exit_code") == run["exit_code"]
                and binding.get("stdout_sha256") == run["stdout_sha256"] == observation_digest(run["stdout"])
                and binding.get("stderr_sha256") == run["stderr_sha256"] == observation_digest(run["stderr"]),
                "Raw execution binding differs from campaign/role/arm/fixture: " + role + "/" + fixture)
        launch_path = binding["launch_path"].replace("\\", "/")
        require(launch_path.casefold().endswith(("/" + execution_member(context, fixture)).casefold()),
                "Recorded execution path is not the bound arm")
        if binary_dir is not None:
            require(launch_path.rsplit("/", 1)[0].casefold() == binary_dir.replace("\\", "/").rstrip("/").casefold(),
                    "Raw execution directory differs from recorded launch directory")


def validate_bound_report(bundle, campaign_data, out, toolchain, role, report):
    reconcile_execution_bindings(bundle, campaign_data, out, toolchain, role, report["fixture_runs"],
                                 binary_dir=report["binary_dir"])


def check_adapter_metrics(runs, host):
    """Match both executing fixtures, not merely NVIDIA enumeration."""
    match = reconcile_fixture_adapter_descriptions(runs)
    require(set(match["descriptions"]) == {"clear_present", "compute_shader"}
            and match["consistent"]
            and str(match["executing_adapter"]).casefold() == host["gpu_model"].casefold(),
            "Raster/compute executing adapter mismatch")
    for run in runs:
        if run["fixture_id"] in ("clear_present", "compute_shader"):
            metrics = parse_fixture_metrics(run["stdout"])
            require(metrics.get("vendor_id") == GPU["vendor_id"]
                    and metrics.get("device_id") == GPU["device_id"],
                    "Executed fixture PCI identity is not RTX 5070 Ti")
            require(bool(parse_loaded_modules(run["stdout"])), "Missing runtime module observation")


def validate_execution(root, validation, host):
    require(validation.get("passed") is True
            and validation.get("d3d12_validation_enabled") is True,
            "Validation-enabled fixture execution failed")
    runs = validation["fixture_runs"]
    require(len(runs) == 3 and {row["fixture_id"] for row in runs} == set(FIXTURES),
            "Incomplete validation fixture observations")
    for run in runs:
        fixture = run["fixture_id"]
        raw = run["stdout"]
        err = run["stderr"]
        require(run["executable"] == FIXTURES[fixture] and run["exit_code"] == 0
                and run["execution_status"] == "passed"
                and (fixture == "empty_player" or bool(raw))
                and run["stdout_sha256"] == observation_digest(raw)
                and run["stderr_sha256"] == observation_digest(err)
                and run["metrics"] == parse_fixture_metrics(raw)
                and run["d3d12_validation_clean"] is True
                and parse_validation_evidence(raw, err)["d3d12_validation_clean"] is True,
                "Invalid execution/validation observation: " + fixture)
        if fixture == "compute_shader":
            readback = parse_observed_compute_readback(raw, load_compute_expected_output(root))
            require(readback["elements_match"] is True and readback["hash_match"] is True
                    and readback == run["readback"], "Compute readback mismatch")
    check_adapter_metrics(runs, host)


def verified_comparison(root, bundle, selected):
    assert_evidence_tree(root, root / "benchmarks", require_repro=True)
    comparison = generate_size_comparison_report(root)
    require(comparison["selected_toolchain"] == selected
            and comparison["smaller_verified_toolchain"] == selected
            and comparison["selection_reconciled"] is False
            and all(row["verification_status"] == "verified"
                    and row["identical_import_closure"] is True
                    for row in comparison["fixture_comparisons"])
            and len(comparison["fixture_comparisons"]) == 3,
            "Verified size comparison does not support committed selection")
    provenance = resolve_artifact_provenance(root, selected_dir(bundle, selected))
    require(provenance["toolchain_id"] == selected
            and provenance["source"] == "recorded_ledger_artifact_hash"
            and provenance["artifact_sha256"] == {fixture: file_id(selected_dir(bundle, selected) / exe)["sha256"]
                                                  for fixture, exe in FIXTURES.items()},
            "Selected executable provenance mismatch")
    return comparison, provenance


def check_benchmark(root, record, provenance, host):
    require(record["verification_status"] == "verified" and record["benchmark_passed"] is True
            and record["hardware_tier"] == "rtx_50_series_desktop"
            and record["artifact_provenance"] == provenance
            and record["unavailable_measurements"] == [], "RTX50 benchmark is incomplete")
    meta = record["environment_metadata"]
    require(meta["gpu_model"].casefold() == host["gpu_model"].casefold()
            and int(meta["gpu_vendor_id"], 16) == GPU["vendor_id"]
            and int(meta["gpu_device_id"], 16) == GPU["device_id"]
            and meta["os_build"] == host["os_build"]
            and meta["nvidia_driver_version"] == host["nvidia_driver_version"]
            and meta["wddm_driver_version"] == host["wddm_driver_version"],
            "RTX50 record differs from the measured physical host")
    validate_file_against_schema(root / PHYSICAL_REPORT, root / "schemas/benchmark-result.schema.json")


def validation_preflight(deploy, host, path):
    """Check required read-only environment while the debug layer may still be absent."""
    absence = probe_sdk_absence(deploy, system32_dir=system32())
    observation = {"sdk_absence_checks": absence}
    write(path, observation)
    require(all(value is True for key, value in absence.items() if key != "d3d12_debug_layer_absent"),
            "Developer runtime contamination before qualification: " +
            ", ".join(key for key, value in absence.items() if key != "d3d12_debug_layer_absent" and not value))
    metadata, driver_settings = benchmark_environment(host, [deploy / exe for exe in FIXTURES.values()])
    write(path, {**observation, "metadata": metadata, "nvidia_drs": driver_settings})
    return absence


def run_physical(root, bundle, selected, host, out, campaign_data):
    deploy = selected_dir(bundle, selected)
    absence = validation_preflight(deploy, host, out / "validation-preflight.json")
    write(out / "validation-role-absence.json", absence)
    require(absence["d3d12_debug_layer_absent"] is False
            and all(value is True for key, value in absence.items() if key != "d3d12_debug_layer_absent"),
            "Validation role needs actual debug layer and no other developer runtime contamination")
    # Run both toolchains on their original arm-A deploy directory. A/B byte
    # equality was verified independently before any executable is launched.
    for toolchain in BUILDS:
        arm = bundle / "arms" / toolchain / "a"
        observer = ExecutionObserver(bundle, campaign_data, out, toolchain, "validation")
        validation = execute_release_fixture_validation(root, arm, timeout_seconds=120, execution_observer=observer)
        write(out / (toolchain + "-validation.json"), validation)
        validate_bound_report(bundle, campaign_data, out, toolchain, "validation", validation)
        validate_execution(root, validation, host["identity"])
        # NW-01 ledger accounting is per fixture: sibling EXEs would be
        # rejected as unexpected sidecars. Preserve exact measured bytes in
        # the existing isolated staging layout; do not broaden closure.
        ledger_arm = root / "build" / "nw51-ledger" / toolchain
        for fixture, exe in FIXTURES.items():
            dest = ledger_arm / "staging" / fixture / exe
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(arm / exe, dest)
            require(file_id(dest) == file_id(arm / exe), "Isolated fixture copy mismatch")
        recorded = record_release_ledgers(
            root, ledger_arm, toolchain_id=toolchain,
            deterministic_repro_verified=True, pdb_debugging_verified=True,
            fixture_execution_verified=True,
            runtime_metrics_by_fixture=extract_runtime_metrics_by_fixture(validation),
        )
        write(out / (toolchain + "-recording.json"), recorded)
        require(recorded["verification_status"] == "verified", "Physical recording incomplete: " + toolchain)
    comparison, provenance = verified_comparison(root, bundle, selected)
    write(out / "size-comparison.json", comparison)
    # Measure the actual profile and power settings. Warm means an actual
    # successful preceding execution and explicit file read, not a cache hit.
    metadata, driver_settings = benchmark_environment(host, [deploy / exe for exe in FIXTURES.values()])
    observer = ExecutionObserver(bundle, campaign_data, out, selected, "warm-prime")
    prime = execute_release_fixture_validation(root, deploy, timeout_seconds=120, execution_observer=observer)
    write(out / "selected-warm-prime.json", prime)
    validate_bound_report(bundle, campaign_data, out, selected, "warm-prime", prime)
    validate_execution(root, prime, host["identity"])
    for exe in FIXTURES.values():
        file_id(deploy / exe)
    metadata.update(driver_shader_cache_state="warm_primed", os_file_cache_state="warm")
    write(out / "benchmark-environment.json", {"metadata": metadata, "nvidia_drs": driver_settings,
          "warm_condition": "Actual same-byte validation run followed by file reads; no cache-hit claim"})
    result = capture_benchmark_result(
        root, deploy, hardware_tier="rtx_50_series_desktop", system_environment=metadata,
        validation_output_path=out / "selected-benchmark-execution.json",
        timeout_seconds=120,
        execution_observer=ExecutionObserver(bundle, campaign_data, out, selected, "benchmark"),
    )
    execution = read(out / "selected-benchmark-execution.json")
    validate_bound_report(bundle, campaign_data, out, selected, "benchmark", execution)
    validate_execution(root, execution, host["identity"])
    check_benchmark(root, result, provenance, host["identity"])
    # Fail if observed policy changed across the timed operation.
    after, after_drs = benchmark_environment(host, [deploy / exe for exe in FIXTURES.values()])
    write(out / "benchmark-environment-after.json", {"metadata": after, "nvidia_drs": after_drs})
    require(after_drs == driver_settings and all(metadata[key] == value for key, value in after.items()),
            "Benchmark power/cache policy changed during execution")
    require(physical_host()["identity"] == host["identity"], "Physical host changed during validation")
    for rel in DERIVED:
        target = out / "derived" / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / rel, target)


def reconcile_recorded_ledgers(root, bundle, toolchain, recording, validation):
    metrics = extract_runtime_metrics_by_fixture(validation)
    for fixture, exe in FIXTURES.items():
        row = recording["recorded_fixtures"][fixture]
        suffix = {"clang-cl-lld": "clang-cl", "msvc-ltcg": "msvc-ltcg"}[toolchain]
        stem = {"empty_player": "empty-player", "clear_present": "clear-present",
                "compute_shader": "compute-fixture"}[fixture]
        name = f"{stem}-{suffix}-release.json"
        ledger = read(root / "benchmarks/ledgers" / name)
        actual = file_id(bundle / "arms" / toolchain / "a" / exe)
        require(row["ledger"] == name and row["sha256"] == actual["sha256"]
                and row["total_distributed_bytes"] == actual["bytes"]
                and ledger["fixture_id"] == fixture and ledger["toolchain_id"] == toolchain
                and ledger["runtime_metrics"] == metrics[fixture]
                and ledger["total_distributed_bytes"] == actual["bytes"],
                "Stage 1 ledger differs from raw execution: " + fixture)


def reconcile_benchmark_record(root, deploy, out, record, execution, host):
    before = read(out / "benchmark-environment.json")
    after = read(out / "benchmark-environment-after.json")
    metadata = before["metadata"]
    expected = {key: host[key] for key in ("gpu_model", "cpu_model", "os_build",
                "nvidia_driver_version", "wddm_driver_version", "refresh_hz")}
    expected["gpu_architecture"] = GPU["architecture"]
    require(all(metadata.get(key) == value for key, value in expected.items())
            and metadata.get("driver_shader_cache_state") == "warm_primed"
            and metadata.get("os_file_cache_state") == "warm"
            and set(after["metadata"]) == set(metadata) - {"driver_shader_cache_state", "os_file_cache_state"}
            and all(metadata[key] == value for key, value in after["metadata"].items())
            and before["nvidia_drs"] == after["nvidia_drs"]
            and set(before["nvidia_drs"]) == set(FIXTURES.values()),
            "Benchmark before/after environment or cache evidence mismatch")
    powers = {row["power"]["value"] for row in before["nvidia_drs"].values()}
    names = {0: "Adaptive", 1: "Prefer maximum performance", 2: "Driver controlled",
             3: "Prefer consistent performance", 4: "Prefer minimum", 5: "Optimal power"}
    require(len(powers) == 1 and names.get(next(iter(powers))) == metadata["nvidia_power_management_mode"]
            and all(row["shader_disk_cache"]["value"] == 1 for row in before["nvidia_drs"].values()),
            "Benchmark raw driver power/cache observations disagree")
    derived = derive_benchmark_result(
        root, deploy, execution, hardware_tier="rtx_50_series_desktop",
        system_environment=metadata,
    )
    require(record == derived, "Benchmark record differs from raw execution and environment")


def restore_physical(root, bundle, selected, out, host, campaign_data):
    """Revalidate measured stage data and source-owned identities before resume."""
    for rel in DERIVED:
        shutil.copyfile(out / "derived" / rel, root / rel)
    source = assert_source_pins(root, read(root / "benchmarks/toolchain-manifest.v1.json"))
    require(source["selected_toolchain"]["toolchain_id"] == selected, "Selected toolchain changed")
    for toolchain in BUILDS:
        validation = read(out / (toolchain + "-validation.json"))
        validate_bound_report(bundle, campaign_data, out, toolchain, "validation", validation)
        validate_execution(root, validation, host)
        recording = read(out / (toolchain + "-recording.json"))
        require(recording["toolchain_id"] == toolchain and recording["verification_status"] == "verified"
                and set(recording["recorded_fixtures"]) == set(FIXTURES)
                and all(recording["recorded_fixtures"][fixture]["sha256"]
                        == file_id(bundle / "arms" / toolchain / "a" / exe)["sha256"]
                        and recording["recorded_fixtures"][fixture]["verification_status"] == "verified"
                        for fixture, exe in FIXTURES.items()),
                "Recorded Stage 1 fixture bytes mismatch")
        reconcile_recorded_ledgers(root, bundle, toolchain, recording, validation)
    prime = read(out / "selected-warm-prime.json")
    validate_bound_report(bundle, campaign_data, out, selected, "warm-prime", prime)
    validate_execution(root, prime, host)
    execution = read(out / "selected-benchmark-execution.json")
    validate_bound_report(bundle, campaign_data, out, selected, "benchmark", execution)
    validate_execution(root, execution, host)
    comparison, provenance = verified_comparison(root, bundle, selected)
    require(comparison == read(out / "size-comparison.json"), "Stage 1 size comparison changed")
    record = read(root / PHYSICAL_REPORT)
    check_benchmark(root, record, provenance, host)
    reconcile_benchmark_record(root, selected_dir(bundle, selected), out, record, execution, host)
    absence = read(out / "validation-role-absence.json")
    require(absence["d3d12_debug_layer_absent"] is False
            and all(value is True for key, value in absence.items() if key != "d3d12_debug_layer_absent"),
            "Stage 1 lacks real validation/contaminated-clean witness")
    return provenance


def run_clean(root, bundle, selected, host, out, provenance, campaign_data):
    deploy = selected_dir(bundle, selected)
    absence = probe_sdk_absence(deploy, system32_dir=system32())
    write(out / "clean-role-absence.json", absence)
    require(all(absence.values()), "Actual CleanSystem absence probes failed; use a clean OS, do not mask components")
    # A missing debug layer must cause the *actual* validation-enabled
    # raster and compute paths to fail with the intended typed diagnostic.
    observer = ExecutionObserver(bundle, campaign_data, out, selected, "missing-debug-layer")
    negative = execute_release_fixture_validation(root, deploy, timeout_seconds=120,
                                                 execution_observer=observer, force_diagnostics=True)
    write(out / "debug-layer-absent-negative.json", negative)
    validate_bound_report(bundle, campaign_data, out, selected, "missing-debug-layer", negative)
    validate_debug_absent(negative)
    override = {key: host["identity"][key] for key in ("os_build", "gpu_model", "nvidia_driver_version")}
    code, summary = run_clean_system_mode(root, deploy, system32_dir=system32(),
                                          system_environment=override,
                                          timeout_seconds=120, raw_output_dir=out / "raw",
                                          execution_observer=ExecutionObserver(bundle, campaign_data, out, selected, "clean"))
    write(out / "clean-summary.json", summary)
    shutil.copyfile(root / CLEAN_REPORT, out / "clean-system-validation.json")
    require(code == 0, "CleanSystem verifier failed")
    validate_clean(root, out, provenance, host["identity"], bundle, selected, campaign_data)
    require(physical_host()["identity"] == host["identity"], "Physical host changed during CleanSystem")


def validate_debug_absent(negative):
    require(negative.get("passed") is False, "Missing-layer negative did not fail")
    runs = negative["fixture_runs"]
    require(len(runs) == 3 and {row["fixture_id"] for row in runs} == set(FIXTURES),
            "Missing debug-layer negative observations")
    for run in runs:
        if run["fixture_id"] == "empty_player":
            require(run["exit_code"] == 0, "Empty fixture failed on clean OS")
        else:
            require(run["exit_code"] == 26 and "DebugLayerUnavailable" in (run["stdout"] + run["stderr"])
                    and "Graphics Tools" in (run["stdout"] + run["stderr"]),
                    "Expected actual DebugLayerUnavailable diagnostic")


def reconcile_clean_modules(record, raw_runs):
    observed = []
    for run in raw_runs:
        for module in parse_loaded_modules(run["stdout"]):
            if module not in observed:
                observed.append(module)
    classified = classify_loaded_module_evidence(observed)
    evidence = record["offline_shader_execution_evidence"]
    require(bool(observed) and evidence["observed_loaded_modules"] == observed
            and all(evidence.get(key) == value for key, value in classified.items())
            and not any(classified[key] for key in ("runtime_dxcompiler_loaded",
                        "runtime_d3dcompiler_loaded", "agility_d3d12core_redist_loaded",
                        "d3d12core_classification_unknown")),
            "CleanSystem raw module classification mismatch")


def validate_clean_observation(row, raw, err):
    fixture = row["fixture_id"]
    require(row["exit_code"] == 0 and row["execution_status"] == "passed"
            and row["executable"] == FIXTURES[fixture]
            and (fixture == "empty_player" or bool(raw))
            and row["stdout_sha256"] == observation_digest(raw)
            and row["stderr_sha256"] == observation_digest(err)
            and parse_validation_evidence(raw, err)["d3d12_validation_clean"] is True
            and all(row.get(key) == value for key, value in parse_validation_evidence(raw, err).items())
            and row["metrics"] == parse_fixture_metrics(raw)
            and row["observed_loaded_modules"] == parse_loaded_modules(raw)
            and row["stderr_tail"] == (err.strip().splitlines()[-1][:500] if err.strip() else None),
            "CleanSystem raw observation mismatch")


def validate_clean(root, out, provenance, host, bundle, selected, campaign_data):
    deploy = selected_dir(bundle, selected)
    absence = read(out / "clean-role-absence.json")
    negative = read(out / "debug-layer-absent-negative.json")
    validate_bound_report(bundle, campaign_data, out, selected, "missing-debug-layer", negative)
    validate_debug_absent(negative)
    summary = read(out / "clean-summary.json")
    path = out / "clean-system-validation.json"
    validate_file_against_schema(path, root / "schemas/clean-system-report.schema.json")
    record = read(path)
    require(all(absence.values()) and summary["mode"] == "CleanSystem"
            and summary["clean_system_passed"] is True and summary["verification_status"] == "verified"
            and record["clean_system_passed"] is True and record["verification_status"] == "verified"
            and record["sdk_absence_checks"] == summary["sdk_absence_checks"] == absence
            and record["artifact_provenance"] == summary["artifact_provenance"] == provenance
            and summary["dependency_closure_failures"] == []
            and summary["embedded_dxil_verified"] is True
            and record["offline_shader_execution_evidence"]["runtime_module_evidence_source"]
                == "observed_fixture_module_inventory"
            and record["system_environment"]["gpu_model"].casefold() == host["gpu_model"].casefold()
            and record["system_environment"]["nvidia_driver_version"] == host["nvidia_driver_version"]
            and record["system_environment"]["os_build"] == host["os_build"],
            "CleanSystem evidence failed admission")
    require(summary["fixture_runs"] == record["fixture_runs"]
            and summary["system_environment"] == record["system_environment"],
            "CleanSystem summary differs from retained report")
    deployed = record["deployed_dependency_inventory"]
    actual_files = [{"file_name": exe, "size_bytes": file_id(deploy / exe)["bytes"],
                     "sha256": file_id(deploy / exe)["sha256"], "category": "executable"}
                    for exe in FIXTURES.values()]
    require(len(deployed["deployed_files"]) == len(actual_files)
            and sorted(deployed["deployed_files"], key=lambda row: row["file_name"])
                == sorted(actual_files, key=lambda row: row["file_name"])
            and deployed["unexpected_sidecars_found"] == []
            and summary["total_distributed_bytes"] == deployed["total_distributed_bytes"]
                == sum(row["size_bytes"] for row in actual_files),
            "CleanSystem deployed file identities mismatch")
    raw_runs = []
    for row in record["fixture_runs"]:
        fixture = row["fixture_id"]
        raw = (out / "raw" / (fixture + ".stdout.txt")).read_bytes().decode("utf-8")
        err = (out / "raw" / (fixture + ".stderr.txt")).read_bytes().decode("utf-8")
        validate_clean_observation(row, raw, err)
        if fixture == "compute_shader":
            observed = parse_observed_compute_readback(raw, load_compute_expected_output(root))
            evidence = record["offline_shader_execution_evidence"]
            require(observed["elements_match"] is True and observed["hash_match"] is True
                    and row["readback"] == observed
                    and evidence["expected_output_sha256"] == load_compute_expected_output(root)["output_sha256"]
                    and evidence["observed_output_sha256"] == observed["observed_output_sha256"]
                    and evidence["output_verified"] is True,
                    "CleanSystem raw compute readback mismatch")
        raw_runs.append({**row, "stdout": raw, "stderr": err})
    require(len(raw_runs) == 3 and {row["fixture_id"] for row in raw_runs} == set(FIXTURES),
            "Incomplete CleanSystem raw observations")
    reconcile_execution_bindings(bundle, campaign_data, out, selected, "clean", raw_runs,
                                 bindings=read(out / "clean-execution-bindings.json"))
    check_adapter_metrics(raw_runs, host)
    adapter = reconcile_fixture_adapter_descriptions(raw_runs)
    require(record["adapter_execution_evidence"] == {
        "executing_adapter": adapter["executing_adapter"], "consistent": adapter["consistent"],
        "fixture_descriptions": adapter["descriptions"],
    }, "CleanSystem raw adapter report mismatch")
    reconcile_clean_modules(record, raw_runs)


def campaign(work, receipt, host, selected):
    work.mkdir(parents=True, exist_ok=True)
    names = inventory(work)  # Reject linked/reparse result paths before reading them.
    path = work / "campaign.json"
    expected = {"receipt": receipt, "host_identity": host["identity"], "selected_toolchain": selected}
    if not path.exists():
        require(all(name.startswith(("collector-", "launcher-failure-")) and "/" not in name
                    for name in names), "Unexpected or stale files in new campaign directory")
        write(path, {"campaign_id": str(uuid.uuid4()), "created_at": timestamp(), **expected})
    value = read(path)
    require(all(value.get(key) == item for key, item in expected.items()),
            "Campaign source/host/adapter/driver changed; preserve old results and start a fresh campaign")
    require(str(uuid.UUID(value["campaign_id"])) == value["campaign_id"], "Invalid campaign ID")
    return value


def load_stage(work, name, campaign_data):
    path = work / (name + ".json")
    if not path.exists():
        return None
    state = read(path)
    require(state.get("stage") == name and state.get("campaign") == campaign_data
            and state.get("passed") is True, "Foreign or failed stage state")
    attempt = state["attempt"]
    require(str(uuid.UUID(attempt)) == attempt, "Invalid stage attempt")
    out = work / "attempts" / attempt
    require(out.is_dir() and "failure.json" not in inventory(out)
            and inventory(out) == set(state["files"]), "Stage output inventory mismatch")
    require(all(file_id(out / rel) == identity for rel, identity in state["files"].items()),
            "Stage evidence hash/size mismatch")
    require(read(out / "host.json")["identity"] == campaign_data["host_identity"],
            "Stage host identity mismatch")
    return out


def seal_stage(work, name, campaign_data, out):
    write(work / (name + ".json"), {
        "stage": name, "campaign": campaign_data, "attempt": out.name,
        "passed": True, "completed_at": timestamp(),
        "files": {name: file_id(out / name) for name in sorted(inventory(out))},
    })


def preserve_inputs(work, bundle):
    # Return original hosted evidence alongside physically derived results;
    # never overwrite an existing original or accept a modified copy.
    names = ("bundle-manifest.json", "offline/compute_fixture.dxil",
             *("hosted/" + name for name in HOSTED),
             *("measurements/" + rel for rel in MEASUREMENTS))
    target = work / "original-inputs"
    if not target.exists():
        pending = work / ("original-inputs-" + str(uuid.uuid4()) + ".pending")
        pending.mkdir()
        for rel in names:
            dest = pending / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(bundle / rel, dest)
        os.replace(pending, target)
    require(inventory(target) == set(names)
            and all(file_id(target / rel) == file_id(bundle / rel) for rel in names),
            "Original hosted evidence changed")


def write_completion(work, campaign_data):
    projection = {
        "campaign": campaign_data, "rtx5070_ti_passed": True, "clean_system_passed": True,
        "rtx40": "not_run_task_specific_owner_disposition_required",
        "full_baseline_passed": False, "legacy_release_certified": False,
        "stage1": file_id(work / "stage1.json"), "stage2": file_id(work / "stage2.json"),
        "status": "measured_nw51_acceptance_pending_coordinator_reconciliation",
    }
    # Recreate an interrupted projection only from independently revalidated
    # stage receipts; an unrelated prior success file never authorizes a run.
    existing = work / "NW51-completion.json"
    if existing.exists():
        require(read(existing) == projection, "Stale or foreign completion projection")
    else:
        write(existing, projection)


def execute(command, root, bundle, receipt, work, selected):
    require(not (bundle == work or bundle in work.parents or work in bundle.parents),
            "Results must be outside immutable bundle")
    require(source_head(root) == receipt["identity"]["source"], "Verifier source changed")
    host = physical_host()
    campaign_data = campaign(work, receipt, host, selected)
    preserve_inputs(work, bundle)
    stage1 = load_stage(work, "stage1", campaign_data)
    stage2 = load_stage(work, "stage2", campaign_data)
    require(stage1 is not None or stage2 is None, "CleanSystem state exists without Stage 1")
    provenance = restore_physical(root, bundle, selected, stage1, host["identity"], campaign_data) if stage1 else None
    if stage2:
        validate_clean(root, stage2, provenance, host["identity"], bundle, selected, campaign_data)
        write_completion(work, campaign_data)
    else:
        require(not (work / "NW51-completion.json").exists(), "Completion projection exists without both stages")
    if command == "status":
        if stage1 is None:
            validation_preflight(selected_dir(bundle, selected), host,
                                 work / ("preflight-" + str(uuid.uuid4()) + ".json"))
        print(json.dumps({"stage1": stage1 is not None, "stage2": stage2 is not None,
                          "campaign_id": campaign_data["campaign_id"]}))
        return 0
    require(not stage2, "Campaign already completed")
    name = "stage1" if command == "physical" else "stage2"
    require((command == "physical" and stage1 is None) or (command == "clean" and stage1 is not None),
            "Invalid stage transition")
    out = work / "attempts" / str(uuid.uuid4())
    out.mkdir(parents=True)
    write(out / "host.json", host)
    try:
        if command == "physical":
            run_physical(root, bundle, selected, host, out, campaign_data)
        else:
            run_clean(root, bundle, selected, host, out, provenance, campaign_data)
        seal_stage(work, name, campaign_data, out)
    except Exception as exc:
        write(out / "failure.json", {"stage": name, "error": str(exc), "at": timestamp()})
        raise
    if command == "clean":
        write_completion(work, campaign_data)
    print(json.dumps({"stage": name, "passed": True, "campaign_id": campaign_data["campaign_id"]}))
    return 0
