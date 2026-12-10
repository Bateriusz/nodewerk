"""Preserve all incumbent peer behavior before optional NW12A side publication."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

from wait_oracle import validate_nw12a_terminal_receipt

NW05 = "tests/test_nw05_real_export.py::test_real_pe_export_is_byte_identical_in_clean_directories"
NW09 = "tests/test_nw09_review_fixes.py::test_real_generated_stateful_player_launches_with_link_metadata"


def require_native_test(node):
    """The exact native test must actually pass; pytest exit 0 can also mean skipped."""
    import pytest
    if node not in {NW05, NW09}:
        raise ValueError("unrecognized NW12A incumbent peer")
    reports = []

    class Results:
        def pytest_runtest_logreport(self, report):
            reports.append((report.nodeid, report.when, report.outcome, hasattr(report, "wasxfail")))

    result = pytest.main([node, "-v"], plugins=[Results()])
    expected = [(node, phase, "passed", False) for phase in ("setup", "call", "teardown")]
    if result != pytest.ExitCode.OK or reports != expected:
        raise ValueError(f"required incumbent NW12A peer did not actually pass: {node}")


def run_peers(transfer, *, run=subprocess.run):
    root = Path(transfer)
    # Force the exact original prebuilt transfer paths, not the tests' fallback builds.
    if not (root / "nw05").is_dir() or not (root / "nw09/stateful.exe").is_file():
        raise ValueError("missing incumbent NW05/NW09 real runtime transfer")
    for node, key, value in ((NW05, "NW05_RUNTIME_BUNDLE_INPUT", root / "nw05"),
                             (NW09, "NW09_REAL_PLAYER_RUNTIME_INPUT", root / "nw09/stateful.exe")):
        run([sys.executable, __file__, "--test", node], check=True, env={**os.environ, key: str(value)})
    run([sys.executable, "tools/nw09_ci_examples.py", "--player-template",
         str(root / "player/nw_procedural_image_player.exe"), "--output-dir",
         str(root / "examples"), "--smoke-only"], check=True)


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--test":
        require_native_test(sys.argv[2])
        return
    if len(sys.argv) != 1:
        raise ValueError("unrecognized NW12A delivery guard input")
    from product_plan import check
    plan = json.loads(os.environ["PLAN"])
    check(plan)
    validate_nw12a_terminal_receipt(
        json.loads(os.environ["NW12A_GENERATED_TERMINAL"]), plan=plan,
        run_id=int(os.environ["GITHUB_RUN_ID"]), attempt=int(os.environ["GITHUB_RUN_ATTEMPT"]),
        generated_id=int(os.environ["NW12A_GENERATED_ARTIFACT_ID"]), digest=os.environ["NW12A_GENERATED_DIGEST"],
    )
    if os.name != "nt":
        raise ValueError("incumbent NW12A runtime peers require hosted Windows")
    run_peers(Path(os.environ["RUNNER_TEMP"]) / "nw01-runtime-smoke-inputs")


if __name__ == "__main__":
    main()
