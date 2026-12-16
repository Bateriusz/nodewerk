"""One explicitly selected opt-in timing-only Windows measurement, never qualification."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys


def test_two_package_bound_leaves_timing_only():
    if sys.platform != "win32":
        raise RuntimeError("The exact stock Windows Focused owner is required")
    root = Path(__file__).resolve().parents[1]
    fixture = root / "fixtures/nwp-retained-v12-geometry-tables/windows-build-feasibility"
    spec = spec_from_file_location("nw295_private_timing_owner", fixture / "timing_owner.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("Missing immutable timing-only fixture body")
    sys.path.insert(0, str(fixture))
    try:
        module = module_from_spec(spec)
        spec.loader.exec_module(module)
        module.run(root, fixture)
    finally:
        sys.path.remove(str(fixture))
