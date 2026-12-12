"""Share only immutable release inputs; each consumer configures its own local build tree."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil

MEMBERS = (
    "staging/procedural_image_player/nw_procedural_image_player.exe",
    "shaders/generated/compute_fixture_dxil.h",
    "shaders/generated/display_fixture_dxil.h",
)
EXPECTED = {
    "CMAKE_GENERATOR": "Ninja",
    "CMAKE_BUILD_TYPE": "MinSizeRel",
    "NW_ACTIVE_TOOLCHAIN_ID": "msvc-ltcg",
    "NW_BUILD_PROFILE": "release",
    "NW_ENFORCE_PINNED_TOOLCHAIN": "ON",
    "NW_ENABLE_CRT_ELIMINATION_EXPERIMENT": "OFF",
    "NW_USE_INBOX_UCRT": "ON",
    "NW07_CAPTURE_CONTROLS": "OFF",
    "NW10_COMPACT_PACKAGE": "OFF",
    "NW13_NATIVE_UHD_READER": "ON",
    "NW05_FROZEN_EMBEDDED_SPECIALIZATION": "OFF",
}


def cache_entries(root: Path) -> dict[str, tuple[str, str]]:
    entries = {}
    for line in (root / "CMakeCache.txt").read_text(encoding="utf-8").splitlines():
        if line.startswith(("#", "//")) or "=" not in line or ":" not in line.split("=", 1)[0]:
            continue
        key_type, value = line.split("=", 1)
        key, kind = key_type.split(":", 1)
        entries[key] = (kind, value)
    return entries


def configuration(root: Path) -> dict:
    entries = cache_entries(root)
    if entries.get("NW_CI_FAST_BUILD", ("BOOL", "OFF"))[1] != "OFF":
        raise ValueError("nonshipping CI fast template cannot be admitted as a release input")
    for key, value in EXPECTED.items():
        if entries.get(key, (None, None))[1] != value:
            raise ValueError(f"release template configuration mismatch: {key}")
    effective = {
        key: value for key, (kind, value) in entries.items()
        if key in EXPECTED or (key.startswith("NW") and kind == "BOOL")
        or key.startswith(("CMAKE_CXX_FLAGS", "CMAKE_EXE_LINKER_FLAGS"))
    }
    # Absolute tool paths are local; compare exact toolchain definition and
    # actual resolved compiler/linker/DXC/Ninja binaries, not foreign CMake state.
    tools = {}
    for key, default in (("CMAKE_TOOLCHAIN_FILE", ""), ("CMAKE_CXX_COMPILER", "cl.exe"),
                         ("CMAKE_LINKER", "link.exe"), ("NW_DXC_EXECUTABLE", "dxc.exe"),
                         ("CMAKE_MAKE_PROGRAM", "ninja.exe")):
        value = entries.get(key, (None, default))[1]
        path = Path(value)
        if not path.is_file():
            resolved = shutil.which(value)
            if resolved is None:
                raise ValueError(f"unresolved release build tool: {key}")
            path = Path(resolved)
        with path.open("rb") as stream:
            tools[key] = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"effective": effective, "tools": tools}


def stage(build: Path, payload: Path) -> None:
    signature = configuration(build)
    payload.mkdir(parents=True, exist_ok=False)
    for name in MEMBERS:
        source = build / name
        if not source.is_file() or source.is_symlink() or source.stat().st_size == 0:
            raise ValueError(f"missing release input: {name}")
        target = payload / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    (payload / "release-signature.json").write_text(json.dumps(signature, sort_keys=True) + "\n", encoding="utf-8")


def install(build: Path, payload: Path) -> None:
    if configuration(build) != json.loads((payload / "release-signature.json").read_text(encoding="utf-8")):
        raise ValueError("local release configuration differs from the verified producer")
    for name in MEMBERS:
        source, target = payload / name, build / name
        if not source.is_file() or source.is_symlink() or source.stat().st_size == 0 or target.exists():
            raise ValueError(f"invalid or pre-existing release input: {name}")
    for name in MEMBERS:
        target = build / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(payload / name, target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("stage", "install"))
    parser.add_argument("build", type=Path)
    parser.add_argument("payload", type=Path)
    args = parser.parse_args()
    (stage if args.mode == "stage" else install)(args.build, args.payload)
