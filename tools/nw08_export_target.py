"""Read-only Studio export target preflight, not authority to write a file.

Accept the original picker text, *before* Path or normpath can erase traversal,
empty components or a trailing separator. The caller supplies existing directory
roots for the project and every additional dependency. No closure discovery,
toolchain setup, directory creation, overwrite or publication happens here.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
import stat
from typing import Literal


class TargetError(ValueError):
    """The selected destination cannot be proposed for a fresh export."""


@dataclass(frozen=True)
class TargetIntent:
    """An untrusted proposal. Never pass the parent to a directory exporter."""

    action: Literal["package", "executable"]
    parent: Path
    leaf: str


_DEVICE = re.compile(r"(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9¹²³])",
                     re.IGNORECASE | re.ASCII)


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
        # Check the name before the first extension, even for e.g. NUL .a.exe.
        device = part.partition(".")[0].rstrip(" ")
        if (not part or part.endswith((" ", "."))
                or re.search(r'[<>:"/\\|?*\x00-\x1f\ud800-\udfff]', part)
                or _DEVICE.fullmatch(device) or re.search(r"~[0-9]", part)):
            raise TargetError("Use unambiguous long path names without traversal or reserved characters.")
    return Path(raw)


def _directory(path: Path) -> Path:
    # Observe ancestors in order, never intentionally descending into a link.
    for folder in (*reversed(path.parents), path):
        info = folder.lstat()
        if (not stat.S_ISDIR(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise TargetError("Choose existing directories without links or reparse points.")
    return path.resolve(strict=True)


def _overlap(a: Path, b: Path) -> bool:
    # Conservative Windows-style comparison on portable hosts too, not a
    # substitute for volume/file IDs. Compare components, not string prefixes.
    left = tuple(part.casefold() for part in a.parts)
    right = tuple(part.casefold() for part in b.parts)
    return left[:len(right)] == right or right[:len(left)] == left


def plan_target(action: Literal["package", "executable"], selected: str, *,
                project_root: Path, dependency_roots: tuple[Path, ...]) -> TargetIntent:
    """Propose one explicit, presently absent file outside the protected trees.

    Only a preliminary native lookup: aliases, volume and directory identities,
    access, races and atomic no-replace need a separate handle-bound check at
    publication. A successful lookup reserves nothing, even on Windows.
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
        parent = _directory(target.parent)
        for root in roots:
            if _overlap(parent, _directory(root)):
                raise TargetError("Choose a destination outside the project and its dependencies.")
        try:
            target.lstat()  # A dangling symlink is an existing entry too.
        except FileNotFoundError:
            return TargetIntent(action, target.parent, target.name)
    except OSError as exc:
        raise TargetError("Cannot inspect the export path. Check directories and permissions.") from exc
    raise TargetError("Destination already exists. Choose a new filename.")
