"""NW-57 Studio-only Windows native dependency census.

System admission remains explicit and separate from the shipping player
closure. Presence on the build runner is never authority to classify an
unknown DLL as inbox or to redistribute it. Classify every normal and
delay import before rejecting the package, including every importing PE.
"""
from pathlib import PurePosixPath
import re

SCHEMA = "nw57.studio-pe-closure.v1"

# Windows 11 inbox components for the Studio authoring role. The CPython
# 3.12.16 PCbuild/pythoncore.vcxproj and _msi.vcxproj explicitly link
# pathcch.lib and msi.lib; these are OS DLLs, not distributable sidecars.
# Reviewed the remaining PCbuild link inputs, OpenSSL 3.5.10 VC-WIN64
# link configuration and the exact Tcl/Tk binary dependency revision
# c807be2b19bafc06767b2ed8afec4d5f9a9553b2. The actual extracted archive
# import census is still authoritative for completeness.
INBOX = frozenset(name + ".dll" for name in """
advapi32 avrt bcrypt bcryptprimitives cabinet cfgmgr32 clbcatq comctl32 comdlg32
crypt32 cryptbase cryptnet cryptsp d2d1 d3d12 d3d11 dbghelp dnsapi dsound
dwmapi dwrite dxgi gdi32 gdi32full hid imm32 iphlpapi kernel32 kernelbase
ksuser mf mfplat mfreadwrite mfuuid mmdevapi mpr msi msasn1 msimg32 msvcrt
mswsock ncrypt netapi32 normaliz ntdll ole32 oleacc oleaut32 pathcch powrprof propsys
psapi rpcrt4 runtimeobject secur32 setupapi shcore shell32 shlwapi sspicli
ucrtbase user32 userenv usp10 uxtheme version winhttp wininet winmm winscard
wintrust wldap32 ws2_32 wtsapi32 xaudio2_9 windowscodecs win32u
""".split()) | {"winspool.drv"}

CRT = frozenset({
    "concrt140.dll", "msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll",
    "msvcp140_atomic_wait.dll", "msvcp140_codecvt_ids.dll",
    "vcruntime140.dll", "vcruntime140_1.dll", "vcruntime140_threads.dll",
})

# Reject paths/ADS and malformed contract names instead of treating arbitrary
# strings with an API-set prefix as Windows dependencies.
IMPORT_NAME = re.compile(r"[a-z0-9][a-z0-9_.+-]*\.(?:dll|drv|pyd|exe)")
API_SET = re.compile(r"(?:api|ext)-ms-win-[a-z0-9-]+-l[0-9]+-[0-9]+-[0-9]+\.dll")
DEBUG = re.compile(r"(?:ucrtbased|msvcp\d+(?:_[a-z0-9]+)?d|vcruntime\d+(?:_[a-z0-9]+)?d|concrt\d+d|d3d12sdklayers|dxgidebug)\.dll")
FORBIDDEN = frozenset({
    "d3d12core.dll", "winpixeventruntime.dll", "nvapi64.dll", "amd_ags_x64.dll",
    "nvngx_dlss.dll", "nvngx_dlssd.dll", "nvngx_dlssg.dll",
})


def local_provider(members, importer, dll):
    path = PurePosixPath(importer)
    roots = [path.parent]
    if importer.startswith("python/"):
        roots += [PurePosixPath("python"), PurePosixPath("python/DLLs")]
    for root in roots:
        match = members.get((root / dll).as_posix().casefold())
        if match is not None:
            return match
    return None


def classify(images, scan_errors):
    """Pure, deterministic classification of actual parsed x64 images.

    images maps package-relative PE paths to separate normal/delay tables.
    Only successfully parsed staged images can satisfy a local import.
    scan_errors are retained even when other images can still be inspected.
    """
    members = {name.casefold(): name for name in images}
    rows = []
    pending = set()
    system = set()
    api_sets = set()
    for name, image in sorted(images.items()):
        normal = set(image["imports"])
        delay = set(image["delay_imports"])
        for dll in sorted(normal | delay):
            row = {"importer": name, "dll": dll,
                   "normal": dll in normal, "delay": dll in delay}
            if not IMPORT_NAME.fullmatch(dll) or ".." in dll:
                row["resolution"] = "invalid-import-name"
            elif DEBUG.fullmatch(dll) or dll in FORBIDDEN:
                row["resolution"] = "forbidden-debug-or-vendor-runtime"
            elif name.startswith("bin/") and dll in CRT:
                row["resolution"] = "forbidden-native-dynamic-crt"
            else:
                provider = local_provider(members, name, dll)
                if dll in INBOX or API_SET.fullmatch(dll):
                    if provider is not None:
                        row.update(resolution="forbidden-system-shadow", provider=provider)
                    elif dll in INBOX:
                        row["resolution"] = "windows-inbox"
                        system.add(dll)
                    else:
                        row["resolution"] = "windows-api-set"
                        api_sets.add(dll)
                elif provider is not None:
                    row.update(resolution="bundled", provider=provider)
                elif dll in CRT and name.startswith(("python/", "dxc/")):
                    family = name.split("/", 1)[0]
                    target = family + "/" + dll
                    row.update(resolution="needs-release-crt", provider=target)
                    pending.add(target)
                else:
                    row["resolution"] = "unresolved"
            rows.append(row)
    blockers = [row for row in rows if row["resolution"] not in {
        "windows-inbox", "windows-api-set", "bundled", "needs-release-crt",
    }]
    return {
        "schema": SCHEMA, "images": dict(sorted(images.items())),
        "scan_errors": dict(sorted(scan_errors.items())),
        "imports": rows, "required_system_dlls": sorted(system),
        "required_api_sets": sorted(api_sets), "missing_release_crt": sorted(pending),
        "blockers": blockers,
    }


def combined_imports(audit):
    return {name: sorted(set(row["imports"]) | set(row["delay_imports"]))
            for name, row in audit["images"].items()}


def failure_message(audit):
    # Report every distinct failure, not just the first sorted importer.
    issues = [f"{name}: {reason}" for name, reason in audit["scan_errors"].items()]
    issues += [f"{row['resolution']}: {row['dll']} in {row['importer']}"
               for row in audit["blockers"]]
    return "Studio PE dependency closure rejected:\n" + "\n".join(issues)
