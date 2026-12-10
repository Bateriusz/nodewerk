"""Native CI must never turn an unavailable configured toolchain or missing PE into a PASS."""
import os
import pytest

@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    if os.environ.get("NODEWERK_STRICT_NATIVE") == "1" and report.skipped:
        reason=str(report.longrepr)
        # OS permissions/drive layout vary by hosted Windows image. These two
        # local-filesystem tests have asserted positive POSIX coverage as well.
        allowed={"test_prepare_evidence_commit_guardrails_and_optional_new_commit": "filesystem symlinks are unavailable on this host", "test_archive_accepts_relative_package_path":"package and repository are on different drives"}
        if not any(item.name==n and why in reason for n,why in allowed.items()):
            report.outcome="failed"
            report.longrepr=f"unexpected native skip in {item.nodeid}: {reason}"
