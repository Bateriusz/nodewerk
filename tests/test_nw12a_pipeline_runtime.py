from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import time

import pytest

from tools.ci import nw12a_runtime as runtime

_LUID = "1234ABCD:00007654"
_OTHER = "1234ABCD:00007655"
_PREFIX = "NODEWERK_SELECTED_ADAPTER_LUID"
_IMAGE = "a" * 16


def _process(*, stdout="", stderr="", code=0):
    return subprocess.CompletedProcess(args=[], returncode=code, stdout=stdout, stderr=stderr)


def _marker(luid=_LUID):
    return f"{_PREFIX}={luid}\n"


def _probe(luid=_LUID, **changes):
    return {"v": 1, "method": "EnumWarpAdapter", "software": True, "feature_level": "12_0",
            "adapter_luid": luid, **changes}


@pytest.mark.parametrize("negative", ["", _marker(_OTHER), _marker()*2,
    f" {_marker()}", _marker(_LUID.lower()), f"{_marker()}{_PREFIX} is unknown\n",
])
def test_each_child_needs_one_canonical_exact_selected_stderr_luid(negative):
    assert runtime.selected_luid("stock diagnostics\n" + _marker(), _LUID) == _LUID
    with pytest.raises(ValueError, match="missing, malformed, duplicate or wrong"):
        runtime.selected_luid(negative, _LUID)


@pytest.mark.parametrize("bad_claim", [
    {"method": "DefaultSoftware"},
    {"software": 1},
    {"software": False},
    {"feature_level": "11_0"},
    {"adapter_luid": "00000000:00000000"},
    {"untrusted": True},
])
def test_warp_authority_refuses_description_only_or_generic_software(tmp_path, bad_claim):
    probe = tmp_path / "warp.exe"
    probe.write_bytes(b"frozen probe")
    with pytest.raises(ValueError):
        runtime.warp_authority(probe, hashlib.sha256(probe.read_bytes()).hexdigest(),
                               lambda *a, **k: _process(stdout=json.dumps(_probe(**bad_claim))), 10)


def test_probe_runs_exact_pe_without_requested_luid_and_is_immutable(tmp_path, monkeypatch):
    probe = tmp_path / "warp.exe"
    probe.write_bytes(b"frozen probe")
    digest = hashlib.sha256(probe.read_bytes()).hexdigest()
    monkeypatch.setenv("NODEWERK_ADAPTER_LUID", _OTHER)
    monkeypatch.setenv("GH_TOKEN", "a secret fixture")
    monkeypatch.setenv("SystemRoot", "expected stock Windows path")

    def current(args, **kw):
        assert args == [str(probe)] and kw["timeout"] == 10
        assert "NODEWERK_ADAPTER_LUID" not in kw["env"] and "GH_TOKEN" not in kw["env"]
        assert kw["env"]["SystemRoot"] == "expected stock Windows path"
        return _process(stdout=json.dumps(_probe()))

    assert runtime.warp_authority(probe, digest, current, 10)["adapter_luid"] == _LUID
    probe.write_bytes(b"foreign PE")
    with pytest.raises(ValueError, match="differs"):
        runtime.warp_authority(probe, digest, current, 10)


@pytest.mark.parametrize("failure", ["stdout-only", "wrong", "duplicate", "changed-pe", "duplicate-tick",
                                     "image-hash-missing", "nonzero", "wrong-tick"])
def test_warp_failure_in_one_required_observation_stays_red(tmp_path, failure):
    exe = tmp_path / "neon-breach.exe"
    exe.write_bytes(b"exact release")
    sha = hashlib.sha256(exe.read_bytes()).hexdigest()
    stdout = f"NW05_LINK_MANIFEST_VERIFIED=1\nNW05_EXPLICIT_TICK=2400\nNW05_IMAGE_FNV64={_IMAGE}\n"
    stderr = _marker()
    if failure == "stdout-only":
        stdout += stderr
        stderr = ""
    if failure == "wrong":
        stderr = _marker(_OTHER)
    if failure == "duplicate":
        stderr *= 2
    if failure == "duplicate-tick":
        stdout += "NW05_EXPLICIT_TICK=2400\n"
    if failure == "image-hash-missing":
        stdout = stdout.replace("NW05_IMAGE_FNV64=" + _IMAGE, "")
    if failure == "wrong-tick":
        stdout = stdout.replace("EXPLICIT_TICK=2400", "EXPLICIT_TICK=2401")

    def runner(args, **kw):
        assert kw["env"]["NODEWERK_ADAPTER_LUID"] == _LUID
        assert "NODEWERK_DEBUG_MODE" not in kw["env"] and "GITHUB_TOKEN" not in kw["env"]
        if failure == "changed-pe":
            exe.write_bytes(b"new")
        return _process(stdout=stdout, stderr=stderr, code=5 if failure == "nonzero" else 0)

    proof = runtime.ObservedChildren(expected={"release:c:at": (exe, sha, 2400, None, None)},
                                     warp=_probe(), run=runner, deadline=time.monotonic() + 30)
    with pytest.raises(ValueError):
        proof("release:c:at", [str(exe), "--tick", "2400"], timeout=90, tick=2400,
              environment={"NodeWerk_Adapter_Luid": _OTHER, "NODEWERK_DEBUG_MODE": "1", "GITHUB_TOKEN": "fixture"})
    assert not proof.results
    with pytest.raises(ValueError, match="incomplete"):
        proof.complete()


def test_release_chapters_and_same_diagnostic_all_use_actual_warp_receipts(tmp_path, monkeypatch):
    evidence = tmp_path / "transfer" / "nw12a"
    release, diagnostic = evidence / "release", evidence / "diagnostic"
    release.mkdir(parents=True)
    diagnostic.mkdir()
    context = {"run": 11, "attempt": 2}
    identity = {"package_sha256": "p", "nwas_sha256": "n"}
    transfer = {"context": context, "runtime_executed": False, "release_identity": identity,
                "members": {"release": {}, "diagnostic": {}}, "warp_probe": {}}
    for path in runtime.producer._PRODUCT:
        if path == "SHA256SUMS.txt":
            continue
        member = release / path
        member.parent.mkdir(exist_ok=True)
        member.write_bytes(path.encode())
        transfer["members"]["release"][path] = runtime.producer._sha_file(member)
    (release / "SHA256SUMS.txt").write_text(runtime.audio_demo._distribution_hashes(release), encoding="ascii")
    diag_pe = diagnostic / runtime.capture.CAPTURE_EXE
    diag_pe.write_bytes(b"diagnostic")
    transfer["members"]["diagnostic"][diag_pe.name] = runtime.producer._sha_file(diag_pe)
    probe = evidence / runtime.producer._PROBE_NAME
    probe.write_bytes(b"frozen probe")
    transfer["warp_probe"]["executable_sha256"] = runtime.producer._sha_file(probe)

    def fake_capture(bundle, exe, out, *, invoke):
        assert exe == release / "neon-breach.exe"
        invoke("diagnostic", [str(bundle / diag_pe.name)], timeout=600, tick=0)
        out.mkdir()
        frames = []
        for tick in runtime.capture.CAPTURE_TICKS:
            name = f"frame-{tick:07d}.png"
            p = out / name
            p.write_bytes(str(tick).encode())
            frames.append({"tick": tick, "png": name, "png_sha256": runtime.producer._sha_file(p)})
        (out / "capture-report.json").write_text(json.dumps({"status": "passed", "frames": frames}))
        (out / "contact-sheet.png").write_bytes(b"synthetic sheet")
        (out / "capture.log").write_bytes(b"synthetic log")
    monkeypatch.setattr(runtime.capture, "capture_bundle", fake_capture)
    expectations = runtime._expectations(evidence, transfer)

    def run(args, *, timeout, env):
        path = Path(args[0])
        if path == probe:
            assert "NODEWERK_ADAPTER_LUID" not in env
            return _process(stdout=json.dumps(_probe()))
        assert env["NODEWERK_ADAPTER_LUID"] == _LUID
        assert timeout <= 20
        stdout = "NW05_LINK_MANIFEST_VERIFIED=1\n"
        if path == diag_pe:
            return _process(stdout=stdout + "".join(f"NW07_CAPTURE_TICK={x}\n" for x in runtime.capture.CAPTURE_TICKS),
                            stderr=_marker())
        tick = int(args[args.index("--tick") + 1])
        fields = {(pixels, history) for exe, _, tick_value, pixels, history in expectations.values()
                  if exe == path and tick == tick_value}
        assert len(fields) == 1
        pixels, history = fields.pop()
        stdout += f"NW05_EXPLICIT_TICK={tick}\nNW05_IMAGE_FNV64={_IMAGE}\n"
        if pixels is not None:
            stdout += f"NW05_FIRST_PIXEL={pixels}\n"
        if history is not None:
            stdout += f"NW05_HISTORY_SIMULATION_TICK={history}\n"
        return _process(stdout=stdout, stderr=_marker())

    output = tmp_path / "observed"
    data = runtime.perform(tmp_path / "transfer", output, context=context, transfer=transfer,
                           generated={"id": 5}, budget=20, run=run)
    assert set(data["observations"]) == set(expectations)
    assert {row["selected_luid"] for row in data["observations"].values()} == {_LUID}
    assert [row["tick"] for row in data["preview_frames"]] == list(runtime.capture.CAPTURE_TICKS)
    assert json.loads((output / "runtime-proof.json").read_bytes()) == data
    assert data["physical_execution"] is False


def test_host_process_output_and_deadline_have_finite_limits(monkeypatch):
    import os
    import sys

    env = runtime.scoped_environment(os.environ)
    assert runtime._run([sys.executable, "-c", "print('small test payload')"],
                        timeout=5, env=env).stdout == "small test payload\n"
    monkeypatch.setattr(runtime, "_MAX_OUTPUT", 512)
    with pytest.raises(ValueError, match="byte limit"):
        runtime._run([sys.executable, "-c", "print('x'*513)"], timeout=5, env=env)
    with pytest.raises(TimeoutError, match="deadline"):
        runtime._run([sys.executable, "-c", "import time; time.sleep(20)"], timeout=.1, env=env)
