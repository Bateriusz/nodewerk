"""Explicit Windows selector for the authored Candytron clip 06 Common proof."""
from pathlib import Path
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools/ci'))


@pytest.mark.skipif(sys.platform!='win32',reason='explicit Windows software Common proof')
def test_clip06_generated_common():
    from candy_clip06_native import produce

    produce()
