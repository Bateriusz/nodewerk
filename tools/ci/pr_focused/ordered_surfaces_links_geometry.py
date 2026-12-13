"""Frozen complete-source overlap admission for the second native arm.

The original (752,272) point omitted legacy camera-depth writers and is
invalid. Its replacement is selected from source geometry only and binds all
six writers, ordinary clipping/culling and the actual additive image mapping.
Native ordinary/black-image comparison remains mandatory.
"""
import ordered_surfaces_source_geometry as complete

PIXEL = complete.PIXEL
LAYERS = complete.LAYERS


def preregister(document,tick):
    complete.need(tick == complete.TICK,"different frozen overlap tick")
    return complete.overlap(document)
