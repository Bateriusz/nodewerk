"""Comparable stat metadata for hosted NW-01 custody, not native FileIdInfo."""
from enum import Enum
import os
import stat
from typing import NamedTuple


WINDOWS = os.name == "nt"


class Stage(Enum):
    PATH = "member path check failed"
    HANDLE = "member handle check failed"
    IDENTITY = "member identity/metadata check failed"
    LENGTH = "member length check failed"


class CustodyError(ValueError):
    def __init__(self, stage: Stage) -> None:
        self.stage = stage
        super().__init__(stage.value)


class Signature(NamedTuple):
    device: int
    inode: int
    size: int
    modified_ns: int
    change_or_creation_ns: int
    birth_ns: int | None


def signature(info, stage: Stage) -> Signature:
    mode, links = (getattr(info, name, None) for name in ("st_mode", "st_nlink"))
    attributes = getattr(info, "st_file_attributes", None if WINDOWS else 0)
    if (type(mode) is not int or not stat.S_ISREG(mode) or type(links) is not int or links != 1
            or type(attributes) is not int or attributes < 0 or attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise CustodyError(stage)
    device, inode, size, modified, ctime = (getattr(info, name, None) for name in (
        "st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns",
    ))
    birth = getattr(info, "st_birthtime_ns", None) if WINDOWS else None
    if (any(type(value) is not int for value in (device, inode, modified, ctime))
            or (WINDOWS and (device <= 0 or inode <= 0 or type(birth) is not int))):
        raise CustodyError(Stage.IDENTITY)
    if type(size) is not int:
        raise CustodyError(Stage.LENGTH)
    return Signature(device, inode, size, modified, ctime, birth)


def cross_matches(path: Signature, handle: Signature) -> bool:
    if not WINDOWS:
        return path == handle
    # CPython Windows rewrites path ctime to creation time; fstat keeps raw
    # change time. Only compare birthtime across methods. Within each method
    # callers compare the entire Signature, including its original ctime.
    return (path.device, path.inode, path.size, path.modified_ns, path.birth_ns) == (
        handle.device, handle.inode, handle.size, handle.modified_ns, handle.birth_ns,
    )


def safe_stage(error: BaseException) -> str | None:
    stage = getattr(error, "stage", None) if type(error) is CustodyError else None
    if type(stage) is Stage:
        return stage.value
    return None
