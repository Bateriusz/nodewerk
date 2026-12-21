"""Advisory Studio export target probe, not a filesystem admission check.

Accept the original picker text, *before* Path or normpath can erase traversal,
empty components or a trailing separator. The caller supplies existing directory
roots for the project and every additional dependency. No closure discovery,
toolchain setup, directory creation, overwrite or publication happens here.

Keep this probe out of the controller/export path until there is a separate
native, no-follow, tag-aware admission boundary. Python's Windows lstat
opens name surrogates such as symlinks and junctions directly, but may
resolve other reparse points as stat does (https://docs.python.org/3/library/os.html#os.lstat).
Returned metadata and path resolution do not establish confinement, even at
the time of the probe.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
import stat
from typing import Literal


class TargetError(ValueError):
    """The probe rejected the path spelling or its observed metadata."""


@dataclass(frozen=True)
class TargetProposal:
    """Picker intent only. Contains no verified directory identity or write authority."""

    action: Literal["package", "executable"]
    picker_text: str


_DEVICE = re.compile(r"(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9¹²³])",
                     re.IGNORECASE | re.ASCII)


def is_unambiguous_component(part: str) -> bool:
    """Conservative portable spelling check, not an OS identity check."""
    # Check before the first extension, even for e.g. NUL .a.exe.
    device = part.partition(".")[0].rstrip(" ")
    return bool(part and not part.endswith((" ", "."))
                and not re.search(r'[<>:"/\\|?*\x00-\x1f\ud800-\udfff]', part)
                and not _DEVICE.fullmatch(device) and not re.search(r"~[0-9]", part))


def _path(raw: str) -> Path:
    if not isinstance(raw, str) or not raw:
        raise TargetError("Choose an absolute path.")
    if os.name == "nt":
        # Ordinary drive-qualified paths only: no UNC, NT or device namespace.
        if not re.match(r"^[A-Za-z]:[\\/]", raw):
            raise TargetError("Choose an absolute drive path.")
        tail = raw[3:].replace("\\", "/")
    else:
        if not raw.startswith("/"):
            raise TargetError("Choose an absolute path.")
        tail = raw[1:]

    for part in tail.split("/"):
        if not is_unambiguous_component(part):
            raise TargetError("Avoid ambiguous path components, traversal, reserved characters and short-name patterns.")
    return Path(raw)


def _observe_directory(path: Path) -> Path:
    # Reject any visible non-directory or reparse flag. The OS may already
    # have resolved a reparse point, and the next lookup may see a changed path.
    for folder in (*reversed(path.parents), path):
        info = folder.lstat()
        if (not stat.S_ISDIR(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise TargetError(
                "Cannot use a component reported as a link, reparse point or non-directory."
            )
    return path.resolve(strict=True)


def _overlap(a: Path, b: Path) -> bool:
    # Conservative Windows-style comparison on portable hosts too, not a
    # substitute for volume/file IDs. Compare components, not string prefixes.
    left = tuple(part.casefold() for part in a.parts)
    right = tuple(part.casefold() for part in b.parts)
    return left[:len(right)] == right or right[:len(left)] == left


def probe_target_intent(action: Literal["package", "executable"], selected: str, *,
                        project_root: Path, dependency_roots: tuple[Path, ...]) -> TargetProposal:
    """Check spelling and advisory metadata; return the original picker intent.

    Reject visible conflicts, including occupied leaves; a missing result is
    only a lookup observation. Before this proposal can enter a controller,
    require native no-follow/tag-aware admission of the destination and inputs.
    Publication additionally requires pinned identities and atomic no-clobber.
    """
    target = _path(selected)
    if action not in ("package", "executable"):
        raise TargetError("Choose Package or Executable.")
    suffix = ".nwp" if action == "package" else ".exe"
    if target.suffix.lower() != suffix or not target.stem.strip(" ."):
        raise TargetError(f"Choose a filename ending in {suffix}.")

    roots = [_path(os.fspath(root)) for root in (project_root, *dependency_roots)]
    if any(_overlap(target.parent, root) for root in roots):
        raise TargetError("Choose a destination outside the project and its dependencies.")
    try:
        parent = _observe_directory(target.parent)
        for root in roots:
            if _overlap(parent, _observe_directory(root)):
                raise TargetError("Choose a destination outside the project and its dependencies.")
        try:
            target.lstat()  # Reject any returned entry, including a dangling symlink.
        except FileNotFoundError:
            return TargetProposal(action, selected)
    except OSError as exc:
        raise TargetError("Cannot inspect the export path. Check directories and permissions.") from exc
    raise TargetError("Destination already exists. Choose a new filename.")
