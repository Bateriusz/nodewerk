"""Explicit Windows software Common selector for the neutral Debris bridge proof."""
from pathlib import Path
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools/ci'))


@pytest.mark.skipif(sys.platform!='win32',reason='explicit Windows software Common proof')
def test_bridge_common_contracts():
    from debris_bridge_native import produce

    produce()
