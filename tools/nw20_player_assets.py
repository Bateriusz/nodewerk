"""Compatibility import for the original title-mask pixel contract.

Use nodewerkc export on productions/nw20/the_cube.nwgraph to author the native
whole-film package. This module does not export or package individual scenes.
"""
from nw20_composition import title_pixels

__all__ = ["title_pixels"]
