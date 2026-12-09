"""Portable tests of the trusted parent running once, never a native fixture."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tools" / "ci"))

import nw01_build_checks_evidence as issuer
import verify_nw01 as verifier

CASES = (
    ("OsVersionUnsupported", "platform_bootstrap", 11),
    ("InboxRuntimeBlocker", "device_and_capability", 25),
    ("PresentationOccluded", "resource_and_queue_init", 36),
    ("ComputeVerificationFailed", "gpu_execution_and_validation", 60),
    ("D3D12ValidationError", "gpu_execution_and_validation", 61),
)
BOUND = b"synthetic release fixture, previously independently measured"


def diagnostic(name, category, code):
    header = (f"[NW-DIAG][exit_code={code}][name={name}][category={category}]"
              "[stage=simulated_failure_injection][hr=0x80004005]")
    if name == "InboxRuntimeBlocker":
        return (header + ' INBOX_RUNTIME_BLOCKER win_build=22631 d3d12_dll=10.0.22621.1'
                ' feature=D3D12 CreateDevice summary="unavailable" recovery="report and stop"\n')
    return header + ' detail="injected" recovery="stop"\n'


class ParentSandbox:
    root = ROOT.parent / "virtual-run" / "outputs"
    scratch = root.parent / "parent-recovery"
    arm = root / "work" / "clang-a"
    target = arm / "staging" / "empty_player" / "nw_empty_player.exe"

    def __init__(self):
        checks = {name: {"passed": True} for name in issuer.CHILD_REQUIRED}
        checks["size_ledgers"] = {"contracts_valid": True}
        child = {"checks": checks, "missing_prerequisites": [], "concrete_failures": [],
                 "observed_member_sha256": {}}
        code, phase = verifier._finish_build_checks(child, defer_recovery=True)
        assert code == 0 and phase["build_checks_passed"] is False
        self.members = {"build-checks.json": issuer.encoded(phase)}
        self.raw = BOUND
        self.calls = []
        self.dirs = set()
        self.creds = {"GH_TOKEN": "secret", "GITHUB_ENV": "secret", "ACTIONS_RUNTIME_TOKEN": "secret",
                      "PYTHONSTARTUP": "secret", "TEMP": "ambient", "TMP": "ambient", "PATH": "selected"}

    def run(self, mutation=None):
        def ordinary(path, *, directory=False):
            if directory:
                self.assert_parent_directory(path)
                return None
            if path != self.target:
                raise AssertionError("foreign recovery target")
            return SimpleNamespace(st_dev=1, st_ino=2, st_size=len(self.raw), st_mtime_ns=3, st_ctime_ns=4)

        def snapshot(path, limit):
            if path != self.target or limit != 32 * 1024 * 1024:
                raise AssertionError("unbound or unbounded recovery snapshot")
            return self.raw

        def mkdir(path):
            if path in self.dirs or path not in {self.scratch, self.scratch / "failure-recovery"}:
                raise AssertionError("private recovery slot reused or foreign")
            self.dirs.add(path)

        def native(command, **kwargs):
            name, category, code = CASES[len(self.calls)]
            expected = [str(self.target), "--simulate-failure", name, "--diagnostics"]
            if command != expected:
                raise AssertionError("wrong stock failure invocation")
            self.calls.append(name)
            env = kwargs["env"]
            tmp = str(self.scratch / "failure-recovery")
            assert env["TEMP"] == env["TMP"] == env["TMPDIR"] == tmp
            assert env["PATH"] == "selected" and "secret" not in env.values()
            assert kwargs["cwd"] == tmp and kwargs["check"] is False
            assert kwargs["stdin"] == kwargs["stdout"] == subprocess.DEVNULL
            assert kwargs["stderr"] == subprocess.PIPE and kwargs["timeout"] == 30
            stderr = diagnostic(name, category, code)
            if name == "OsVersionUnsupported" and mutation == "changed-pe":
                self.raw = BOUND[:-1] + b"!"  # Same identity metadata and size, different bytes.
            if name == "InboxRuntimeBlocker":
                if mutation == "exit":
                    code = 11
                if mutation == "stderr":
                    stderr = stderr.replace("feature=", "lost_feature=")
                if mutation == "missing-diagnostic":
                    stderr = ""
            return subprocess.CompletedProcess(command, code, stderr=stderr)

        with (patch.object(issuer, "ordinary", side_effect=ordinary),
              patch.object(issuer, "snapshot", side_effect=snapshot),
              patch.object(issuer.os.path, "lexists", side_effect=self.dirs.__contains__),
              patch.object(Path, "mkdir", mkdir),
              patch.object(verifier, "_private_fixture", return_value=self.target),
              patch.object(verifier, "_ordinary_build_path", side_effect=lambda path, **kw: path),
              patch.object(verifier, "sha256_file", side_effect=lambda path: sha256(self.raw).hexdigest()),
              patch.object(verifier.subprocess, "run", side_effect=native)):
            return issuer.finalize_observations(self.root, self.members, sha256(BOUND).hexdigest(), self.creds)

    def assert_parent_directory(self, path):
        if path not in self.dirs:
            raise AssertionError("not a parent-owned recovery directory")


class ParentRecoveryTests(unittest.TestCase):
    def test_exact_five_original_processes_then_unchanged_public_projection(self):
        fixture = ParentSandbox()
        finalized = fixture.run()
        self.assertEqual(fixture.calls, [row[0] for row in CASES])
        self.assertNotIn(issuer.RECOVERY_REPORT, fixture.members)
        self.assertFalse(json.loads(fixture.members["build-checks.json"])["build_checks_passed"])
        outcome = json.loads(finalized["build-checks.json"])
        self.assertTrue(outcome["build_checks_passed"])
        self.assertEqual(outcome["required_check_names"], list(issuer.REQUIRED))
        self.assertEqual(outcome["observed_member_sha256"][issuer.RECOVERY_REPORT],
                         sha256(finalized[issuer.RECOVERY_REPORT]).hexdigest())
        evidence = json.loads(finalized[issuer.RECOVERY_REPORT])
        self.assertEqual(evidence["observed_exit_codes"], [11, 25, 36, 60, 61])
        self.assertEqual(evidence["pe_sha256"], sha256(BOUND).hexdigest())
        self.assertNotIn("summary=", finalized[issuer.RECOVERY_REPORT].decode())
        with self.assertRaisesRegex(ValueError, "already attempted"):
            fixture.run()
        self.assertEqual(len(fixture.calls), 5)

    def test_forged_child_claim_or_complete_shard_is_not_observation(self):
        honest = ParentSandbox()
        ideal = honest.run()[issuer.RECOVERY_REPORT]
        for field in ("member", "check"):
            with self.subTest(field=field):
                fixture = ParentSandbox()
                if field == "member":
                    fixture.members[issuer.RECOVERY_REPORT] = ideal
                else:
                    summary = json.loads(fixture.members["build-checks.json"])
                    summary["checks"]["failure_recovery"] = {"passed": True, "recorded_to": issuer.RECOVERY_REPORT}
                    fixture.members["build-checks.json"] = issuer.encoded(summary)
                with self.assertRaisesRegex(ValueError, "child may not supply"):
                    fixture.run()
                self.assertEqual(fixture.calls, [])
                self.assertEqual(fixture.dirs, set())

    def test_bad_original_return_or_stderr_never_finalizes_and_cannot_retry(self):
        for mutation in ("exit", "stderr", "missing-diagnostic"):
            with self.subTest(mutation=mutation):
                fixture = ParentSandbox()
                with self.assertRaisesRegex(ValueError, "diagnostic"):
                    fixture.run(mutation)
                self.assertEqual(fixture.calls, [row[0] for row in CASES])
                with self.assertRaisesRegex(ValueError, "already attempted"):
                    fixture.run()
                self.assertEqual(len(fixture.calls), 5)

    def test_bound_fixture_changes_before_or_during_process_and_remaining_cases_stop(self):
        fixture = ParentSandbox()
        fixture.raw = BOUND[:-1] + b"!"
        with self.assertRaisesRegex(ValueError, "executable changed"):
            fixture.run()
        self.assertEqual(fixture.calls, [])
        fixture = ParentSandbox()
        with self.assertRaisesRegex(ValueError, "executable changed"):
            fixture.run("changed-pe")
        self.assertEqual(fixture.calls, ["OsVersionUnsupported"])
        self.assertNotIn(issuer.RECOVERY_REPORT, fixture.members)


if __name__ == "__main__":
    unittest.main()
