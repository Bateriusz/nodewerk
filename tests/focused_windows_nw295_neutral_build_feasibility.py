"""One explicitly selected, hosted Windows build-only Nodewerk measurement."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys


def test_two_package_bound_leaves_static():
    if sys.platform != "win32":
        raise RuntimeError("The exact stock Windows Focused owner is required")
    root = Path(__file__).resolve().parents[1]
    fixture = root / "fixtures/nwp-retained-v12-geometry-tables/windows-build-feasibility"
    spec = spec_from_file_location("nw295_private_build_feasibility", fixture / "owner.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("Missing immutable build-only fixture body")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    module.run(root, fixture)
