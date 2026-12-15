"""Only the explicit authenticated Windows selector may run this proof."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/ci"))


def test_finite_material_shadow_native(capsys):
    import finite_material_native

    with capsys.disabled():
        finite_material_native.produce()
