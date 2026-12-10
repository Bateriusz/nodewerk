"""Finite multipart raster buffer and producer ABI. IDs are local to a leaf."""
from dataclasses import dataclass

# Storage slot, name, usage. Local resource ID = 10 + slot. GPU references
# in RPT2 and commands are relocated by the ordinary whole-film linker.
STORAGE = (
    ("pair_positions", "uav"), ("partial_bounds", "uav"), ("pair_bounds", "uav"),
    ("vertices", "uav"), ("indices", "uav"), ("height", "uav"),
    ("work_a", "uav"), ("work_b", "uav"), ("parts", "srv"),
)
# The grouped ranges are disjoint even for the maximum admitted part count.
INSTANCE_SLOT = 9
ARGUMENT_SLOT = 17
IMAGE_SLOT = 25
COLOR_ID, DEPTH_ID = 50, 51


def buffer_role(slot):
    if 0 <= slot < len(STORAGE):
        return STORAGE[slot]
    for first, prefix, usage in ((INSTANCE_SLOT, "instances", "uav_srv"),
                                  (ARGUMENT_SLOT, "arguments", "uav"),
                                  (IMAGE_SLOT, "display", "uav_srv")):
        if first <= slot < first + 8:
            return f"{prefix}{slot - first}", usage
    raise ValueError(f"unknown multipart storage slot {slot}")


@dataclass(frozen=True)
class Producer:
    """Ordered resource slots in root order. Parts alone is an immutable SRV."""
    entry: str
    slots: tuple[int, ...]
    threads: int
    source: str
