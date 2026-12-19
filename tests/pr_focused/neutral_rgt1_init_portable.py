"""Portable only: no DXC, process, device, or actual WARP qualification."""
import sys
from dataclasses import replace
from hashlib import blake2s
from pathlib import Path
import struct

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/ci/pr_focused"))
import neutral_rgt1_init as witness
from test_nw03_package_contract import make_dxil_container


def fake_container(role):
    # Vary only the structural dummy container identity; never execute these bytes.
    stages = {"cs_6_0": 5, "vs_6_0": 1, "ps_6_0": 0}
    raw = make_dxil_container(shader_type=stages[role.generated.target])
    identity = blake2s(str(role.shader_id).encode(), digest_size=16).digest()
    return raw[:4] + identity + raw[20:]


@pytest.fixture(scope="module")
def arms():
    models = [witness.model_of(witness.source_leaf(flags), fake_container, release=False)
              for flags in (9, 11)]
    return models, tuple(map(witness.wire.encode_package, models))


def test_source_admission_projects_all_eight_slots_and_keeps_one_owned_buffer(arms):
    _, raw = arms
    a, b = witness.admit_pair(*raw, fake_container, release=False)
    assert a.package_bytes is raw[0] and b.package_bytes is raw[1]
    assert tuple(slot for slot, _ in a.writer_sha256) == tuple(sorted(witness.GEOMETRY_WRITERS))
    assert a.writer_sha256 == b.writer_sha256
    assert a.package_sha256 != b.package_sha256
    leaves = [witness.source_leaf(flags) for flags in (9, 11)]
    assert all(a.generated.hlsl == b.generated.hlsl for a, b in zip(leaves[0].shaders, leaves[1].shaders, strict=True))


@pytest.mark.parametrize("bad_index", (0, 1), ids=("arm9", "arm11"))
def test_valid_wrong_peer_rejects_before_preview(arms, bad_index):
    models, raw = arms
    model = models[bad_index]
    shaders = witness.roster(model.shaders, "shader_id")
    assert shaders[601].blob != shaders[604].blob
    bad = replace(model, shaders=tuple(replace(s, blob=shaders[601].blob)
                  if s.shader_id == 604 else s for s in model.shaders))
    mutated = witness.wire.encode_package(bad)
    decoded = witness.wire.decode_package(mutated, allow_dev=True)
    actual = witness.actual_writers(decoded)
    assert set(actual) == witness.GEOMETRY_WRITERS
    assert witness.roster(decoded.shaders, "shader_id")[604].blob == shaders[601].blob
    pair = list(raw)
    pair[bad_index] = mutated
    launches = []
    with pytest.raises(ValueError, match="actual writer 604 differs"):
        launches.extend(witness.admit_pair(*pair, fake_container, release=False))
    assert launches == []


def test_foreign_arm_and_literal_package_reject_before_preview(arms):
    _, raw = arms
    with pytest.raises(ValueError, match="differs from closed source"):
        witness.admit_pair(raw[0], raw[0], fake_container, release=False)
    literal = witness.model_of(witness.source_leaf(9, typed=False), fake_container, release=False)
    with pytest.raises(ValueError, match="differs from closed source"):
        witness.admit(9, witness.wire.encode_package(literal), fake_container, release=False)


def authored_capture(flags):
    def row(values):
        return struct.pack("<8f", *values)
    return b"".join(map(row, ((0,) * 8,) * 24 + tuple(witness.box_rows(flags))))


def test_exact_capture_oracle_and_resealed_a_as_b():
    indices = struct.pack("<60I", *range(60))
    a, b = map(authored_capture, (9, 11))
    witness.compare_captures(a, indices, b, indices)
    last_chart = 24 + 30
    assert struct.unpack_from("<8f", a, last_chart*32) == (-.5,-.5,.5,0,-1,0,0,1)
    assert struct.unpack_from("<8f", b, 24*32) == (.5,-.5,.5,0,0,1,3,1)
    with pytest.raises(ValueError, match="flags 11"):
        witness.compare_captures(a, indices, a, indices)
    with pytest.raises(ValueError, match="wrong identity indices"):
        witness.compare_captures(a, indices, b, indices[:-4] + b"\0" * 4)
    with pytest.raises(ValueError, match="byte extent"):
        witness.compare_captures(a, indices, b[:-1], indices)


def test_authentication_clock_debits_bootstrap_and_rejects_future_or_late(monkeypatch):
    import neutral_rgt1_init_windows as owned

    start = 1797478000000
    monkeypatch.setenv("NW_CI_FOCUSED_STARTED_MS", str(start))
    monkeypatch.setattr(owned.time, "time", lambda: start / 1000 + 125)
    monkeypatch.setattr(owned.time, "monotonic", lambda: 2000.0)
    clock = owned.Clock.enter()
    assert clock.end(680) == 2555 and clock.end(700) == 2575
    monkeypatch.setattr(owned.time, "time", lambda: start / 1000 + 132)
    assert clock.now() == 2007
    monkeypatch.setattr(owned.time, "time", lambda: start / 1000 - 1)
    with pytest.raises(ValueError, match="invalid or expired"):
        owned.Clock.enter()
    monkeypatch.setattr(owned.time, "time", lambda: start / 1000 + 680)
    with pytest.raises(ValueError, match="invalid or expired"):
        owned.Clock.enter()
    monkeypatch.delenv("NW_CI_FOCUSED_STARTED_MS")
    with pytest.raises(ValueError, match="clock missing"):
        owned.Clock.enter()


def test_owner_refuses_insufficient_retirement_reservation(tmp_path, monkeypatch):
    import neutral_rgt1_init_windows as owned

    calls = []
    monkeypatch.setattr(owned.bounded_build, "run_command", lambda *a, **k: calls.append(a))
    family = owned.bounded_build.BuildFamily(clock=lambda: 6.0)
    with pytest.raises(ValueError, match="before owner spawn"):
        owned.owned(family, "fixture", ["must-not-launch"], 15.0, 10.0,
                    stdout=tmp_path / "out", stderr=tmp_path / "err")
    assert calls == [] and list(tmp_path.iterdir()) == []



@pytest.mark.parametrize("rejection", ["mixed", "moved-base", "wrong-ref"])
def test_reviewed_focus_authority_rejects_before_private_setup(tmp_path, monkeypatch, rejection):
    import json
    import neutral_rgt1_init_windows as owned

    destination = tmp_path / "run/evidence/neutral-rgt1-init"
    requested = [owned.SELECTOR]
    context = {
        "pr_number": 299, "repository": "Bateriusz/nodewerk",
        "source_ref": owned.SOURCE_REF, "selector": owned.SELECTOR,
        "base_sha": owned.REVIEWED_BASE,
    }
    expected = {"mixed": "singleton", "moved-base": "reviewed source base", "wrong-ref": "authority"}[rejection]
    if rejection == "mixed":
        requested.append("tests/sibling.py::test_other")
    if rejection == "moved-base":
        context["base_sha"] = "a" * 40
    if rejection == "wrong-ref":
        context["source_ref"] = "refs/heads/unrelated"
    monkeypatch.setenv("FOCUSED_TESTS_JSON", json.dumps(requested))
    monkeypatch.setattr(owned.Clock, "enter", lambda: object())
    calls = []
    monkeypatch.setattr(owned.focused, "focused_context", lambda *_: context)
    monkeypatch.setattr(owned.focused, "build_reader", lambda *a, **k: calls.append("setup"))
    monkeypatch.setattr(owned, "owned", lambda *a, **k: calls.append("preview"))
    with pytest.raises(ValueError, match=expected):
        owned.run(destination)
    assert calls == [] and not destination.parent.parent.exists()


def test_both_readback_allocations_need_the_concurrent_staging_resource():
    import neutral_rgt1_init_windows as owned

    active = {"resources": 12 * 1024**2, "upload": 64 * 1024,
              "descriptor_bytes": 64, "swapchain": 0, "readback": 64 * 1024}
    valid = {**active, "projected": sum(active.values())}
    assert owned.copy_allocation(valid, 1920) == valid
    assert owned.copy_allocation(valid, 240) == valid
    for untrusted in (
            {**valid, "projected": valid["projected"] - valid["readback"]},
            {**valid, "readback": 0, "projected": valid["projected"] - valid["readback"]},
            {**valid, "resources": owned.ENGINE_BUDGET,
             "projected": owned.ENGINE_BUDGET + sum(active.values()) - valid["resources"]}):
        with pytest.raises(ValueError, match="readback-inclusive"):
            owned.copy_allocation(untrusted, 1920)


def test_seal_failure_cannot_leave_pass_in_stock_upload_tree(tmp_path, monkeypatch):
    import json
    from time import monotonic
    from types import SimpleNamespace
    import neutral_rgt1_init_windows as owned

    staging = tmp_path / "private-not-uploaded"
    staging.mkdir()
    output = tmp_path / "evidence/neutral-rgt1-init"
    output.parent.mkdir()
    end = owned.guard.Deadline(monotonic() + 20, "test sealing")

    def fail_after_partial_enclosing_seal(path, *_):
        assert json.loads((path / "receipt.json").read_bytes())["status"] == "passed"
        (path / "payload.json").write_text("partial")
        raise ValueError("injected enclosing seal failure")

    monkeypatch.setattr(owned.focused, "seal", fail_after_partial_enclosing_seal)
    with pytest.raises(ValueError, match="injected enclosing seal failure"):
        owned.promote_evidence(staging, output, {"status": "failed"}, {}, SimpleNamespace(now=monotonic), end)
    assert list(output.parent.iterdir()) == [] and not output.exists()
    assert not (staging / "receipt.json").exists()


def staged_failure_run(tmp_path, monkeypatch):
    """Run the real selector flow with only the external Windows stages injected."""
    from time import monotonic
    from types import SimpleNamespace
    import neutral_rgt1_init_windows as owned

    checkout = tmp_path / "repo"
    workflows = checkout / ".github/workflows"
    workflows.mkdir(parents=True)
    (workflows / "pr-focused-tests.yml").write_text("stock focused workflow")
    context = {"source_sha": "a"*40, "base_sha": "b"*40, "tree": "c"*40,
               "run_id": "919203", "run_attempt": "2"}
    anchor = monotonic()
    clock = SimpleNamespace(now=lambda: anchor, end=lambda seconds: anchor + seconds,
                            start_ms=1797478000000, wall_at_entry=1797478000.0)
    monkeypatch.setattr(owned, "ROOT", checkout)
    monkeypatch.setattr(owned.Clock, "enter", lambda: clock)
    monkeypatch.setattr(owned, "authorize_selector", lambda: context)
    monkeypatch.setattr(owned.development, "git", lambda *_: "d"*40)
    monkeypatch.setattr(owned.focused, "build_reader",
                        lambda *_a, **_k: ({"tools": {"reader": {"path": "mock-preview"}}}, None))
    monkeypatch.setattr(owned, "tool_hashes", lambda _: None)
    monkeypatch.setattr(owned, "byte_control", lambda *_: {"device_opens": 0})
    real_owned = owned.owned
    parsed = b"portable-only fake package"
    shape = {"sha256": witness.digest(parsed), "bytes": len(parsed)}

    def inject_compile(family, label, argv, hard_end, cleanup, *, stdout, stderr):
        if label == "typed INIT source, compile and actual writer closure":
            (stdout.parent / "pre-device.json").write_bytes(owned.guard.encoded({
                "nonexecuted_wrong_peer": 604, "packages": {"9": shape, "11": shape},
            }))
            for flags in (9, 11):
                (stdout.parent / f"arm-{flags}.nwp").write_bytes(parsed)
            return
        return real_owned(family, label, argv, hard_end, cleanup, stdout=stdout, stderr=stderr)

    monkeypatch.setattr(owned, "owned", inject_compile)
    return owned, checkout / "build/pr-focused/evidence/neutral-rgt1-init", context


def retained_attempt_log(stdout, marker):
    import json

    records = [line for line in stdout.splitlines() if line.startswith(marker)]
    assert len(records) == 1 and len(records[0]) < 768
    return json.loads(records[0][len(marker):])


def native_failure_source():
    """Transcribe the actual authored C++ format; no Windows/C++ execution."""
    import ast
    import re

    root = Path(__file__).resolve().parents[2]
    host = (root / "src/studio/nw_studio_preview_host.cpp").read_text(encoding="utf-8")
    overlay = (root / "tools/nw08_authoring_runtime_overlay.py").read_text(encoding="utf-8")
    emit = re.search(r'std::fprintf\(stderr, ("NW299_TYPED_INIT_FAILURE=[^"]+"),', host)
    assert emit is not None
    wire = ast.literal_eval(emit[1]).encode("ascii")

    def closed(label):
        rows = host.split(f"constexpr const char* {label}[] = {{", 1)[1].split("};", 1)[0]
        return {token.encode("ascii") for token in re.findall(r'"([a-z0-9_-]+)"', rows)}

    return host, overlay, wire, closed("kTypedInitStages"), closed("kTypedInitDiagnosticCodes")


def test_authored_native_failure_format_and_real_boundary_calls_match_selector():
    import neutral_rgt1_init_windows as owned

    host, overlay, wire, stages, codes = native_failure_source()
    assert stages == owned.NATIVE_STAGES and codes == owned.NATIVE_CODES
    wired_stages = ((b"vertices-readback", b"fence_wait_failed"),
                    (b"indices-readback", b"readback_allocation_failed"),
                    (b"shutdown", b"d3d12_validation_error"),
                    (b"vertices-write", b"capture-file-write"),
                    (b"indices-write", b"capture-file-close"))
    for args in wired_stages:
        assert owned.first_native_failure(wire % args) == tuple(arg.decode("ascii") for arg in args)
    assert owned.first_native_failure(b"readback_allocation_failed: arbitrary stderr\n") is None
    assert owned.first_native_failure(wire % (b"shutdown", b"unknown-private-code")) is None

    # These assertions tie the wire to the shared first-failure latch and the
    # production observation calls, rather than a fabricated stderr format.
    latch = host.split("struct TypedInitFailure {", 1)[1].split("bool WriteTypedInitBuffer(", 1)[0]
    assert latch.index("if (emitted) return;") < latch.index("std::fprintf(stderr,")
    assert latch.index("std::fprintf(stderr,") < latch.index("std::fflush(stderr);")
    body = host.split("int RunVerifiedTypedRetainedInit(", 1)[1].split("int RunTypedRetainedInit(", 1)[0]
    bindings = [
        "observed.typed_init_failure = &TypedInitFailure::PlayerFailure;",
        "first.stage = TypedInitStage::VertexRead;", "player.readbackTypedRetainedInit(false",
        "first.stage = TypedInitStage::IndexRead;", "player.readbackTypedRetainedInit(true",
        "first.stage = TypedInitStage::Shutdown;", "const auto retired = player.shutdown();",
        "first.stage = TypedInitStage::VertexWrite;",
        'WriteTypedInitBuffer(options.capture_dir + "/vertices.bin", vertices, &first)',
        "first.stage = TypedInitStage::IndexWrite;",
        'WriteTypedInitBuffer(options.capture_dir + "/indices.bin", indices, &first)',
    ]
    assert sorted(body.index(marker) for marker in bindings) == [body.index(marker) for marker in bindings]
    assert "first.Emit();\n        (void)player.shutdown();" in body
    hook = overlay.split("The one-shot observer latches", 1)[1].split("typed retained INIT fail observer before cleanup", 1)[0]
    assert "config_.typed_init_failure(config_.typed_init_failure_context, diagnostic_code);" in hook
    assert hook.index("diagnostic_code);") < hook.index("#if NW05_FROZEN_EMBEDDED_SPECIALIZATION")
    writer = host.split("bool WriteTypedInitBuffer(", 1)[1].split("template <typename Initialize>", 1)[0]
    assert writer.index('failure->Emit("capture-file-write")') < writer.index("CloseHandle(file)")


@pytest.mark.parametrize("first_phase", ["exit", "work-deadline"])
def test_first_owned_cause_logged_without_capture_or_raw_stderr(tmp_path, monkeypatch, capsys, first_phase):
    from types import SimpleNamespace
    owned, target, context = staged_failure_run(tmp_path, monkeypatch)
    spawned = []
    _, _, wire, _, _ = native_failure_source()

    def fail_preview(label, argv, *, emit_stderr, **_unused):
        spawned.append(label)
        scratch = Path(argv[argv.index("--capture-dir") + 1])
        (scratch / "vertices.bin").write_bytes(b"private_capture_marker")
        # Use the actual C++ wire format, split across writes. A raw lookalike
        # and a later cleanup marker must not replace the first valid marker.
        emit_stderr(b"memory_budget_exceeded: C:\\Users\\private_actor\\secret.txt\r\n")
        marker = wire % (b"vertices-readback", b"readback_map_failed")
        emit_stderr(marker[:21])
        emit_stderr(marker[21:])
        emit_stderr(wire % (b"shutdown", b"fence_wait_failed"))
        emit_stderr(b"late cleanup diagnostic token_private_marker\r\n")
        emit_stderr(b"x" * (owned.DIAGNOSTIC_PREFIX + 500) + b"\n")
        return SimpleNamespace(status="failed", returncode=42, safe_to_release=False,
                               primary=SimpleNamespace(phase=first_phase, detail="private fault"),
                               cleanup_faults=["private cleanup path"])

    monkeypatch.setattr(owned.bounded_build, "run_command", fail_preview)
    with pytest.raises(ValueError, match="see NW299_RGT1_FAILURE"):
        owned.run(target)
    stdout = capsys.readouterr().out
    row = retained_attempt_log(stdout, owned.FAILURE_MARKER)
    expected = {"status": "failed", "stage": "arm-9", "cause": "owned-process",
                "owner_phase": first_phase, **context}
    if first_phase == "exit":
        expected.update(exit_code=42, native_boundary="vertices-readback",
                        native_code="readback_map_failed")
    assert row == expected and spawned == ["renderer16 INIT arm 9"]
    assert all(word not in stdout for word in ("private_actor", "private_capture_marker", "token_private_marker",
                                                "late cleanup", "private fault", "private cleanup"))
    assert not target.exists() and list(target.parent.iterdir()) == []


def test_enclosing_seal_failure_retains_first_cause_without_success_or_raw_bytes(tmp_path, monkeypatch, capsys):
    import errno
    import json

    owned, target, context = staged_failure_run(tmp_path, monkeypatch)

    def captured(_clock, _family, output, _reader, flags, _arm, _later):
        capture = output / f"arm-{flags}"
        capture.mkdir()
        vertices, indices = authored_capture(flags), struct.pack("<60I", *range(60))
        (capture / "vertices.bin").write_bytes(vertices)
        (capture / "indices.bin").write_bytes(indices)
        return {"adapter": 1}, {"vertices.bin": vertices, "indices.bin": indices}, {}

    staged = []

    def fail_seal(path, *_unused):
        staged.append(path)
        assert json.loads((path / "receipt.json").read_bytes())["status"] == "passed"
        (path / "payload.json").write_bytes(b"partial")
        raise OSError(errno.ENOSPC, "private disk path must not be copied")

    monkeypatch.setattr(owned, "observe", captured)
    monkeypatch.setattr(owned.focused, "seal", fail_seal)
    with pytest.raises(ValueError, match="see NW299_RGT1_FAILURE"):
        owned.run(target)
    stdout = capsys.readouterr().out
    assert retained_attempt_log(stdout, owned.FAILURE_MARKER) == {
        "status": "failed", "stage": "seal", "cause": "io", "errno": errno.ENOSPC, **context,
    }
    assert "private disk path" not in stdout and "passed" not in stdout
    assert len(staged) == 1 and not (staged[0] / "receipt.json").exists()
    assert not target.exists() and list(target.parent.iterdir()) == []



def stock_typed_readback_codes():
    """Derive the native, positive-length readback closure from the stock source."""
    import re

    root = Path(__file__).resolve().parents[2]
    player = (root / "src/player/package_player.cpp").read_text(encoding="utf-8")
    _host, overlay, _wire, _stages, _codes = native_failure_source()
    assert re.search(r"ReadbackOutputBuffer\(indices \? 13u : 12u, 0u,\s*"
                     r"indices \? 60u \* 4u : 60u \* 32u, bytes\)", overlay)
    body = player.split("ExitCode PackagePlayer::ReadbackOutputBuffer(", 1)[1].split(
        "ExitCode PackagePlayer::readbackDisplayOutput(", 1)[0]
    # Fixed nonzero lengths and a Windows-only preview make these two
    # unrelated feature/host bodies unreachable. Keep all other Fail() guards.
    body, non_windows = body.split("#else\n    static_cast<void>(offset);", 1)
    assert '"readback_requires_native_device"' in non_windows
    before, vendor = body.split("#if NW_PLAYER_DLSS\n    if (length == 0u", 1)
    vendor, after = vendor.split("#endif", 1)
    assert '"reconstructed_image_not_ready"' in vendor
    closed = before + after
    fail = r'\bFail\(\s*(?:ExitCode::[A-Za-z_]+|wait)\s*,\s*"[^"]+"\s*,\s*"([a-z0-9_]+)"'
    codes = {name.encode("ascii") for name in re.findall(fail, closed)}
    assert b"memory_budget_allocation_query_failed" in codes
    assert "WaitForAllFrames(\"readback_image\")" in closed
    drain = player.split("ExitCode PackagePlayer::WaitForAllFrames(", 1)[1].split(
        "bool PackagePlayer::CheckDeviceRemoved(", 1)[0]
    assert re.findall(fail, drain) == ["fence_wait_failed"]
    codes.add(b"fence_wait_failed")
    # The post-submit fence wait returns its actual status, not a stock
    # diagnostic. Do not claim a message from a branch that has none.
    assert re.search(r"if \(wait != ExitCode::Success\) \{\s*defer_release\(\);\s*return wait;", closed)

    cleanup = re.findall(r'(\w+)\(\);\s*return Fail\(\s*ExitCode::[A-Za-z_]+,\s*"readback",'
                         r'\s*"([a-z0-9_]+)"', closed)
    assert set(cleanup) == {
        ("release_now", "readback_command_list_unavailable"),
        ("release_now", "readback_reset_failed"), ("release_now", "readback_close_failed"),
        ("defer_release", "readback_signal_failed"), ("release_now", "readback_map_failed"),
    }
    for cleanup_operation, name in cleanup:
        assert f'("{name}", "{cleanup_operation}", ' in overlay
    assert 'config_.typed_init_failure(config_.typed_init_failure_context, "{diagnostic}");' in overlay
    assert "+ anchor, \"typed retained INIT readback failure before staging cleanup: \" + diagnostic" in overlay
    return codes


def assert_readback_retention(stock, authored_codes, selector_codes):
    missing = stock - (authored_codes & selector_codes)
    assert not missing, "downgraded stock readback codes: " + ", ".join(
        token.decode("ascii") for token in sorted(missing))


def test_all_stock_typed_readback_codes_survive_cpp_and_selector():
    import neutral_rgt1_init_windows as owned

    _host, _overlay, wire, _stages, authored = native_failure_source()
    stock = stock_typed_readback_codes()
    assert_readback_retention(stock, authored, owned.NATIVE_CODES)
    for boundary in (b"vertices-readback", b"indices-readback"):
        observed = {owned.first_native_failure(wire % (boundary, code)) for code in stock}
        assert observed == {(boundary.decode("ascii"), code.decode("ascii")) for code in stock}


@pytest.mark.parametrize("code", [b"readback_reset_failed", b"readback_close_failed",
                                 b"readback_signal_failed", b"readback_map_failed"])
def test_downgraded_and_unstructured_readback_diagnostics_are_rejected(code, monkeypatch):
    import neutral_rgt1_init_windows as owned

    _host, _overlay, wire, _stages, authored = native_failure_source()
    stock, parser = stock_typed_readback_codes(), owned.NATIVE_CODES
    for a, b in ((authored - {code}, parser), (authored, parser - {code})):
        with pytest.raises(AssertionError, match=code.decode("ascii")):
            assert_readback_retention(stock, a, b)
    assert owned.first_native_failure(code + b": stale unmarked stderr\n") is None
    assert owned.first_native_failure(wire % (b"old-readback-stage", code)) is None
    assert owned.first_native_failure(wire % (b"vertices-readback", b"raw:private-data")) is None
    # Retention is tied to the first causal exit, not a late cleanup message.
    marked = owned.first_native_failure(wire % (b"vertices-readback", code))
    assert owned.OwnedFailure("work-deadline", 42, marked).diagnostic is None
    monkeypatch.setattr(owned, "NATIVE_CODES", parser - {code})
    assert owned.first_native_failure(wire % (b"vertices-readback", code)) is None
