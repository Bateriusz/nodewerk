"""One stock Common v1 capture on a physical RTX 5070 Ti."""
from __future__ import annotations

import argparse
import ctypes as c
from ctypes import wintypes as w
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess as sp
import sys
import tempfile
import time
import uuid
import xml.etree.ElementTree as ET

import nw144_stock_warp as stock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hardware_evidence_host import (evaluate_physical_virtualization_probe,
                                    parse_pci_hex, run_windows_text,
                                    windows_virtualization_probe)

PREVIEW = "0597113727259ad9b0cc2c76a997c2f4cba24fb7d336ab54c27f50c71880f524"
PCI = (0x10DE, 0x2C05)
FORMAT = "nw144-stock-v1-rtx-feasibility-v1"


class Luid(c.Structure):
    _fields_ = [("low", w.DWORD), ("high", w.LONG)]


class Desc(c.Structure):
    _fields_ = [
        ("description", w.WCHAR * 128),
        ("vendor", w.UINT), ("device", w.UINT), ("subsystem", w.UINT), ("revision", w.UINT),
        ("dedicated_video", c.c_size_t), ("dedicated_system", c.c_size_t),
        ("shared_system", c.c_size_t), ("luid", Luid), ("flags", w.UINT),
    ]


def adapters():
    """Enumerate IDXGIFactory1 adapters, keeping exact same-boot LUIDs."""
    if os.name != "nt" or c.sizeof(c.c_void_p) != 8:
        raise ValueError("64-bit Windows is required")

    def method(obj, slot, result, *params):
        vtable = c.cast(obj, c.POINTER(c.POINTER(c.c_void_p)))[0]
        return c.WINFUNCTYPE(result, c.c_void_p, *params)(vtable[slot])

    def release(obj):
        method(obj, 2, w.ULONG)(obj)  # IUnknown::Release

    dxgi = c.WinDLL("dxgi.dll", winmode=0x800)  # LOAD_LIBRARY_SEARCH_SYSTEM32
    iid = (c.c_ubyte * 16).from_buffer_copy(
        uuid.UUID("770aae78-f26f-4dba-a829-253c83d1b387").bytes_le)
    create = dxgi.CreateDXGIFactory1
    create.argtypes = [c.c_void_p, c.POINTER(c.c_void_p)]
    create.restype = w.LONG
    factory = c.c_void_p()
    if create(c.byref(iid), c.byref(factory)) < 0 or not factory:
        raise ValueError("CreateDXGIFactory1 failed")
    try:
        enum = method(factory, 12, w.LONG, w.UINT, c.POINTER(c.c_void_p))
        rows = []
        for index in range(257):
            adapter = c.c_void_p()
            result = enum(factory, index, c.byref(adapter))
            if result & 0xFFFFFFFF == 0x887A0002:  # DXGI_ERROR_NOT_FOUND
                return rows
            if result < 0 or not adapter:
                raise ValueError("EnumAdapters1 failed")
            try:
                if index == 256:
                    raise ValueError("DXGI adapter count exceeded")
                desc = Desc()
                if method(adapter, 10, w.LONG, c.POINTER(Desc))(adapter, c.byref(desc)) < 0:
                    raise ValueError("IDXGIAdapter1::GetDesc1 failed")
                rows.append(dict(vendor=desc.vendor, device=desc.device, subsystem=desc.subsystem,
                                 high=desc.luid.high & 0xFFFFFFFF, low=desc.luid.low,
                                 flags=desc.flags))
            finally:
                release(adapter)
        raise AssertionError("unreachable")
    finally:
        release(factory)


def pinned_adapter(rows):
    matches = [row for row in rows if (row["vendor"], row["device"]) == PCI]
    if len(matches) != 1:
        raise ValueError("expected exactly one DXGI RTX 5070 Ti")
    row = matches[0]
    if (row["flags"] & 3 or not row["subsystem"] or not (row["high"] or row["low"])
            or sum((x["high"], x["low"]) == (row["high"], row["low"]) for x in rows) != 1):
        raise ValueError("RTX adapter has an ambiguous or nonlocal DXGI identity")
    return row


def physical_host(adapter):
    if not evaluate_physical_virtualization_probe(windows_virtualization_probe())["valid"]:
        raise ValueError("physical Windows host identity did not qualify")
    windows = Path(os.environ["SystemRoot"])
    candidates = [windows / "System32/nvidia-smi.exe",
                  Path(os.environ["ProgramW6432"]) / "NVIDIA Corporation/NVSMI/nvidia-smi.exe"]
    tool = next((p for p in candidates if p.is_file()), None)
    if tool is None:
        raise ValueError("NVIDIA driver telemetry tool not found")
    nvidia = run_windows_text([tool, "-q", "-x"], check=True).stdout
    if len(nvidia) > 2_000_000 or "<!ENTITY" in nvidia:
        raise ValueError("NVIDIA driver telemetry exceeded limits")
    root = ET.fromstring(nvidia)
    device_id = adapter["device"] << 16 | adapter["vendor"]
    matches = [gpu for gpu in root.findall("./gpu")
               if parse_pci_hex(gpu.findtext("pci/pci_device_id")) == device_id
               and parse_pci_hex(gpu.findtext("pci/pci_sub_system_id")) == adapter["subsystem"]]
    if len(matches) != 1 or matches[0].findtext("gpu_virtualization_mode/virtualization_mode") != "None":
        raise ValueError("NVIDIA physical PCI identity did not qualify")
    ps = windows / "System32/WindowsPowerShell/v1.0/powershell.exe"
    controllers = run_windows_text([ps, "-NoProfile", "-NonInteractive", "-Command",
        "Get-CimInstance Win32_VideoController | ForEach-Object {$_.PNPDeviceID}"], check=True).stdout
    expected = re.compile(r"PCI\\VEN_10DE&DEV_2C05&SUBSYS_%08X(?:&|\\)" % adapter["subsystem"], re.I)
    if sum(expected.match(line.strip()) is not None for line in controllers.splitlines()) != 1:
        raise ValueError("Windows PCI identity did not qualify")
    driver = root.findtext("driver_version") or ""
    if not re.fullmatch(r"[0-9]{1,6}\.[0-9]{1,6}", driver):
        raise ValueError("NVIDIA driver version did not qualify")
    return {"nvidia_driver_version": driver, "windows_build": sys.getwindowsversion().build}


def pinned_file(path, digest):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400
            or info.st_size > stock.EXE_LIMIT or stock.file_sha(path) != digest):
        raise ValueError("unexpected input: " + path.name)


def observed_identity(row, adapter):
    high = row.get("adapter_luid_high")
    identity = {"package_sha256": stock.WIN_PACKAGE_SHA, "adapter_identity_queried": True,
                "adapter_is_software": False, "adapter_luid_low": adapter["low"],
                "adapter_vendor_id": adapter["vendor"], "adapter_device_id": adapter["device"],
                "adapter_subsystem_id": adapter["subsystem"]}
    if (type(high) is not int or not -(1 << 31) <= high < 1 << 31
            or high & 0xFFFFFFFF != adapter["high"]
            or any(type(row.get(k)) is not type(v) or row[k] != v for k, v in identity.items())):
        raise ValueError("preview did not select the pinned hardware adapter/package")
    driver, build = row.get("driver_version"), row.get("windows_build_number")
    if (type(driver) is not str or not re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,6}){3}", driver)
            or type(build) is not int or build <= 0):
        raise ValueError("missing preview driver or Windows build")
    return {"driver_version": driver, "windows_build": build}


def session(command, work, adapter, *, deadline=stock.OPERATION):
    capture = work / "frames"
    capture.mkdir()
    stats = work / "stats.json"
    luid = stock.luid(adapter)
    env = {**os.environ, "NODEWERK_ADAPTER_LUID": luid}
    args = [*command, "--session", "--width", str(stock.WIDTH), "--height", str(stock.HEIGHT),
            "--capture-dir", str(capture), "--stats-json", str(stats)]
    start = time.monotonic()
    proc = sp.Popen(args, cwd=work, env=env, stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.PIPE,
                    creationflags=getattr(sp, "CREATE_NO_WINDOW", 0))
    out = err = None
    try:
        out = stock.PipeReader(proc.stdout, stock.MAX_EVENT)
        err = stock.PipeReader(proc.stderr, stock.MAX_EVENT)
        end = start + deadline["startup"]
        ready = stock.event(out, "startup", end)
        mark = stock.LUID_LINE.fullmatch(err.line("startup", end - time.monotonic()) or b"")
        if time.monotonic() > end or ready.get("event") != "ready" or not mark or mark[1].decode().upper() != luid:
            raise ValueError("preview startup or selected LUID did not qualify")
        identity = observed_identity(ready, adapter)
        reads = []

        def send(message):
            proc.stdin.write(message)
            proc.stdin.flush()

        for count, tick in enumerate(stock.TICKS, 1):
            end = time.monotonic() + deadline["frame"]
            send(f"render {tick}\n".encode("ascii"))
            report = stock.event(out, "frame", end)
            expected = {"event": "rendered", "ok": True, "capture": True, "stats": True,
                        "exit_code": 0, "tick": tick}
            if any(type(report.get(k)) is not type(v) or report[k] != v for k, v in expected.items()):
                raise ValueError("preview did not acknowledge a complete frame")
            if not stats.is_file() or stats.is_symlink() or stats.stat().st_size > stock.MAX_EVENT:
                raise ValueError("missing or oversized preview stats")
            row = stock.bounded_json(stats.read_bytes(), stock.MAX_EVENT)
            expected = {"width": stock.WIDTH, "height": stock.HEIGHT, "fence_retired": True,
                        "session_renders": count, "frames_rendered": count}
            if (not isinstance(row, dict) or observed_identity(row, adapter) != identity
                    or any(type(row.get(k)) is not type(v) or row[k] != v for k, v in expected.items())):
                raise ValueError("preview stats did not certify the frame")
            frame = capture / f"tick_{tick}.rgba32f"
            if set(capture.iterdir()) != {frame}:
                raise ValueError("unexpected preview frame inventory")
            reads.append({"tick": tick, "fence_retired": True, **stock.scan_frame(frame)})
            frame.unlink()
            stats.unlink()
            if time.monotonic() > end:
                raise ValueError("frame deadline exceeded")

        end = time.monotonic() + deadline["retire"]
        send(b"quit\n")
        quit_ack = stock.event(out, "retire", end)
        if (quit_ack != {"event": "shutdown", "ok": True, "fence_retired": True,
                        "session_renders": len(stock.TICKS)}
                or type(quit_ack.get("session_renders")) is not int
                or quit_ack["ok"] is not True or quit_ack["fence_retired"] is not True
                or proc.wait(timeout=max(0.001, end - time.monotonic())) != 0
                or out.line("retire", end - time.monotonic()) != b""
                or err.line("retire", end - time.monotonic()) != b""
                or time.monotonic() > end):
            raise ValueError("preview did not retire cleanly")
        return {"adapter": {**adapter, **identity, "software": False}, "frames": reads,
                "retirement": {"fence_retired": True, "exit_code": 0}}
    finally:
        for reader in (out, err):
            if reader is not None:
                reader.cancel()
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
        for pipe in (proc.stdin, proc.stdout, proc.stderr):
            pipe.close()


def run(bundle, receipt):
    executable, package = bundle / "nodewerk-studio-preview.exe", bundle / "stock-v1.nwp"
    pinned_file(executable, PREVIEW)
    pinned_file(package, stock.WIN_PACKAGE_SHA)
    adapter = pinned_adapter(adapters())
    host = physical_host(adapter)
    with tempfile.TemporaryDirectory(prefix="nw144-rtx-") as directory:
        work = Path(directory)
        preview, payload = work / executable.name, work / package.name
        shutil.copyfile(executable, preview)
        shutil.copyfile(package, payload)
        pinned_file(preview, PREVIEW)
        pinned_file(payload, stock.WIN_PACKAGE_SHA)
        observation = session([str(preview), "--package", str(payload)], work, adapter)
        pinned_file(preview, PREVIEW)
        pinned_file(payload, stock.WIN_PACKAGE_SHA)
    if observation["adapter"]["windows_build"] != host["windows_build"]:
        raise ValueError("preview and host Windows builds differ")
    with receipt.open("x", encoding="utf-8") as output:
        json.dump({"format": FORMAT, "artifact_id": 16127509010, "preview_sha256": PREVIEW,
                   "package_sha256": stock.WIN_PACKAGE_SHA, "host": host, **observation},
                  output, indent=2)
        output.write("\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--receipt", type=Path, required=True)
    args = parser.parse_args()
    try:
        run(args.bundle.resolve(strict=True), args.receipt)
    except (ValueError, OSError, sp.SubprocessError, stock.Failure, ET.ParseError) as error:
        sys.exit(f"NW-144 capture failed: {error}")
