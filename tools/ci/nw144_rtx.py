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
import signal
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

from hardware_evidence_devices import PHYSICAL_DEVICE_TIERS

PREVIEW = "0597113727259ad9b0cc2c76a997c2f4cba24fb7d336ab54c27f50c71880f524"
DEVICE = PHYSICAL_DEVICE_TIERS["desktop_blackwell_representative"]
PCI = (DEVICE["vendor_id"], DEVICE["device_id"])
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


def pinned_adapter(rows, cuda_identity=None):
    matches = [row for row in rows if (row["vendor"], row["device"]) == PCI]
    if cuda_identity is not None:
        matches = [row for row in matches
                   if (row["high"], row["low"], row["subsystem"]) == cuda_identity]
    if len(matches) != 1:
        raise ValueError("expected exactly one DXGI RTX 5070 Ti"
                         if cuda_identity is None else "CUDA LUID did not uniquely match the DXGI RTX 5070 Ti")
    row = matches[0]
    if (row["flags"] & 3 or not row["subsystem"] or not (row["high"] or row["low"])
            or sum((x["high"], x["low"]) == (row["high"], row["low"]) for x in rows) != 1):
        raise ValueError("RTX adapter has an ambiguous or nonlocal DXGI identity")
    return row


def pci_bus_id(text):
    if not isinstance(text, str):
        raise ValueError("missing NVIDIA PCI bus identity")
    match = re.fullmatch(r"([0-9a-f]{4}|[0-9a-f]{8}):([0-9a-f]{2}):([01][0-9a-f])\.([0-7])",
                         text.strip(), re.IGNORECASE)
    if not match or int(match[1], 16) > 0xFFFF:
        raise ValueError("invalid NVIDIA PCI bus identity")
    return f"{int(match[1], 16):04x}:{match[2].lower()}:{match[3].lower()}.{match[4]}"


def cuda_adapter(bus, evidence):
    """Join NVIDIA telemetry's PCI address to the same-boot DXGI LUID."""
    evidence.update(requested_pci_bus=bus, api_status={})
    cuda = c.WinDLL("nvcuda.dll", winmode=0x800)

    def call(name, types, *args):
        function = getattr(cuda, name, None)
        if function is None:
            raise ValueError(f"NVIDIA driver missing {name}")
        function.argtypes = types
        function.restype = c.c_int
        result = function(*args)
        evidence["api_status"][name] = result
        if result:
            raise ValueError(f"{name} failed with CUDA status {result}")

    device = c.c_int()
    observed_bus = c.create_string_buffer(32)
    luid = Luid()
    mask = c.c_uint()
    call("cuInit", (c.c_uint,), 0)
    call("cuDeviceGetByPCIBusId", (c.POINTER(c.c_int), c.c_char_p),
         c.byref(device), bus.encode("ascii"))
    call("cuDeviceGetPCIBusId", (c.c_void_p, c.c_int, c.c_int),
         observed_bus, len(observed_bus), device)
    evidence["observed_pci_bus"] = observed_bus.value.decode("ascii", errors="replace")
    call("cuDeviceGetLuid", (c.c_void_p, c.POINTER(c.c_uint), c.c_int),
         c.byref(luid), c.byref(mask), device)
    evidence.update(high=luid.high & 0xFFFFFFFF, low=luid.low, node_mask=mask.value)
    if pci_bus_id(evidence["observed_pci_bus"]) != bus or mask.value != 1:
        raise ValueError("CUDA PCI address or single-node identity did not qualify")


def corroborate_windows_driver(rows, subsystem, nvidia_driver):
    """Match the physical NVIDIA release before checking DXDiag uniqueness."""
    if not re.fullmatch(r"[0-9]{1,6}\.[0-9]{2}", nvidia_driver):
        raise ValueError("invalid NVIDIA driver release")
    candidates = set()
    for row in rows:
        try:
            pci = tuple(parse_pci_hex(row[key]) for key in ("VendorID", "DeviceID", "SubSysID"))
        except ValueError:
            continue
        version = row["DriverVersion"]
        if pci != (*PCI, subsystem) or not re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,6}){3}", version):
            continue
        # Windows encodes the public NVIDIA version in the final five digits.
        _, _, branch, build = map(int, version.split("."))
        release = (branch % 10) * 10000 + build
        if build < 10000 and f"{release // 100}.{release % 100:02d}" == nvidia_driver:
            candidates.add((version, row["DriverModel"]))
    if not candidates:
        raise ValueError("no Windows PCI/driver record matched the NVIDIA release")
    if len(candidates) != 1:
        raise ValueError("conflicting Windows PCI/driver records matched the NVIDIA release")
    version, model = next(iter(candidates))
    if not re.fullmatch(r"WDDM [0-9]+\.[0-9]+", model):
        raise ValueError("matching Windows driver has no valid WDDM model")
    return version, model


def physical_host(rows, raw):
    dxgi_matches = [row for row in rows if (row["vendor"], row["device"]) == PCI]
    if len(dxgi_matches) <= 1:
        adapter = pinned_adapter(rows)
    else:
        adapter = None
    virtualization = windows_virtualization_probe()
    raw["virtualization"] = virtualization
    if not evaluate_physical_virtualization_probe(virtualization)["valid"]:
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
    raw["nvidia_smi_xml"] = nvidia
    root = ET.fromstring(nvidia)
    device_id = PCI[1] << 16 | PCI[0]
    matches = [gpu for gpu in root.findall("./gpu")
               if parse_pci_hex(gpu.findtext("pci/pci_device_id")) == device_id]
    if len(matches) != 1:
        raise ValueError("NVIDIA physical PCI identity did not qualify")
    gpu = matches[0]
    subsystem = parse_pci_hex(gpu.findtext("pci/pci_sub_system_id"))
    if not subsystem or not any(row["subsystem"] == subsystem for row in dxgi_matches):
        raise ValueError("NVIDIA PCI subsystem did not match DXGI")
    if gpu.findtext("gpu_virtualization_mode/virtualization_mode", "").strip().casefold() != "none":
        raise ValueError("NVIDIA GPU virtualization mode did not qualify")
    selection = "unique_dxgi"
    if adapter is None:
        bus = pci_bus_id(gpu.findtext("pci/pci_bus_id"))
        evidence = raw.setdefault("cuda", {})
        cuda_adapter(bus, evidence)
        adapter = pinned_adapter(rows, (evidence["high"], evidence["low"], subsystem))
        selection = "cuda_pci_luid"
    with tempfile.TemporaryDirectory(prefix="nw144-dxdiag-") as directory:
        path = Path(directory) / "display.xml"
        run_windows_text([windows / "System32/dxdiag.exe", "/whql:off", "/x", path],
                         timeout=60, check=True)
        if path.stat().st_size > 8_000_000:
            raise ValueError("Windows display telemetry exceeded limits")
        display = ET.parse(path)
    fields = ("VendorID", "DeviceID", "SubSysID", "DriverVersion", "DriverModel")
    raw["display"] = [{key: (row.findtext(key) or "").strip() for key in fields}
                      for row in display.findall("./DisplayDevices/DisplayDevice")]
    nvidia_driver = (root.findtext("driver_version") or "").strip()
    windows_driver, wddm = corroborate_windows_driver(raw["display"], adapter["subsystem"], nvidia_driver)
    return adapter, {"nvidia_driver_version": nvidia_driver, "driver_version": windows_driver,
                     "wddm": wddm, "windows_build": sys.getwindowsversion().build,
                     "adapter_selection": selection}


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


class LocalContainment(stock.Containment):
    """The owner route launches an explicit path from private local staging."""
    def launch_image(self, path):
        image = Path(path)
        if not image.is_absolute() or image.suffix.lower() != ".exe" or image.is_symlink():
            raise ValueError("invalid private executable path")
        return str(image)


def session(command, work, adapter, *, deadline=stock.OPERATION, private=None):
    capture = work / "frames"
    capture.mkdir()
    stats = work / "stats.json"
    luid = stock.luid(adapter)
    env = {**os.environ, "NODEWERK_ADAPTER_LUID": luid}
    args = [*command, "--session", "--width", str(stock.WIDTH), "--height", str(stock.HEIGHT),
            "--capture-dir", capture.name, "--stats-json", stats.name]
    start = time.monotonic()
    windows = os.name == "nt"
    if windows:
        env.update(TEMP=str(work), TMP=str(work))
        proc = LocalContainment(work).spawn(args, work, env, application=lambda: args[0], capture=True)
    else:
        proc = sp.Popen(args, cwd=work, env=env, stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.PIPE,
                        start_new_session=True)
    out = err = None
    qualified = False
    try:
        out = stock.PipeReader(proc.stdout, stock.MAX_EVENT)
        err = stock.PipeReader(proc.stderr, stock.MAX_EVENT)
        evidence = private if private is not None else {}

        def read_event(stage, end, key):
            data = out.line(stage, end - time.monotonic())
            evidence[key] = (data or b"").decode("utf-8", errors="replace")
            return stock.bounded_json(data or b"", stock.MAX_EVENT)

        end = start + deadline["startup"]
        ready = read_event("startup", end, "ready")
        marker = err.line("startup", end - time.monotonic()) or b""
        evidence["marker"] = marker.decode("utf-8", errors="replace")
        mark = stock.LUID_LINE.fullmatch(marker)
        if time.monotonic() > end or not isinstance(ready, dict) or ready.get("event") != "ready" or not mark or mark[1].decode().upper() != luid:
            raise ValueError("preview startup or selected LUID did not qualify")
        identity = observed_identity(ready, adapter)
        reads = []

        def send(message):
            proc.stdin.write(message)
            proc.stdin.flush()

        for count, tick in enumerate(stock.TICKS, 1):
            end = time.monotonic() + deadline["frame"]
            send(f"render {tick}\n".encode("ascii"))
            report = read_event("frame", end, f"render_{tick}")
            expected = {"event": "rendered", "ok": True, "capture": True, "stats": True,
                        "exit_code": 0, "tick": tick}
            if (not isinstance(report, dict)
                    or any(type(report.get(k)) is not type(v) or report[k] != v for k, v in expected.items())):
                raise ValueError("preview did not acknowledge a complete frame")
            if not stats.is_file() or stats.is_symlink() or stats.stat().st_size > stock.MAX_EVENT:
                raise ValueError("missing or oversized preview stats")
            data = stats.read_bytes()
            evidence[f"stats_{tick}"] = data.decode("utf-8", errors="replace")
            row = stock.bounded_json(data, stock.MAX_EVENT)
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
        quit_ack = read_event("retire", end, "shutdown")
        exit_code = proc.wait(timeout=max(0.001, end - time.monotonic()))
        evidence["exit_code"] = exit_code
        trailing_stdout = out.line("retire", end - time.monotonic())
        evidence["trailing_stdout"] = (None if trailing_stdout is None
                                       else trailing_stdout.decode("utf-8", errors="replace"))
        trailing_stderr = err.line("retire", end - time.monotonic())
        evidence["trailing_stderr"] = (None if trailing_stderr is None
                                       else trailing_stderr.decode("utf-8", errors="replace"))
        if (quit_ack != {"event": "shutdown", "ok": True, "fence_retired": True,
                        "session_renders": len(stock.TICKS)}
                or type(quit_ack.get("session_renders")) is not int
                or quit_ack["ok"] is not True or quit_ack["fence_retired"] is not True
                or exit_code != 0 or trailing_stdout != b"" or trailing_stderr != b""
                or time.monotonic() > end):
            raise ValueError("preview did not retire cleanly")
        qualified = True
        return {"adapter": {**adapter, **identity, "software": False}, "frames": reads,
                "retirement": {"fence_retired": True, "exit_code": 0}}
    finally:
        if windows:
            proc.finish(force=not qualified, readers=(out, err))
        else:
            if not qualified:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            proc.wait(timeout=5)
            if not stock._close_streams((out, err), (proc.stdin, proc.stdout, proc.stderr)):
                raise ValueError("preview pipe cleanup did not complete")

BUNDLE_FILES = frozenset({
    "stock-v1.nwp", "nodewerk-studio-preview.exe", "tools/ci/nw144_rtx.py",
    "tools/ci/nw144_stock_warp.py", "tools/ci/run-nw144-rtx.ps1",
    "tools/hardware_evidence_host.py", "tools/hardware_evidence_devices.py",
})


def verify_bundle(bundle):
    path = bundle / "manifest.json"
    if not path.is_file() or path.is_symlink() or path.stat().st_size > stock.MAX_EVENT:
        raise ValueError("invalid bundle manifest")
    raw = path.read_bytes()
    manifest = stock.bounded_json(raw, stock.MAX_EVENT)
    if (not isinstance(manifest, dict) or set(manifest) != {"commit", "files"}
            or not re.fullmatch(r"[a-f0-9]{40}", str(manifest["commit"]))
            or not isinstance(manifest["files"], dict) or manifest["files"].keys() != BUNDLE_FILES):
        raise ValueError("invalid bundle manifest inventory")
    for name, digest in manifest["files"].items():
        if not stock.valid_sha(digest):
            raise ValueError("invalid bundle manifest hash")
        pinned_file(bundle / name, digest)
    return manifest["commit"], stock.sha(raw)


def sample(bundle, private, outcome):
    commit, manifest = verify_bundle(bundle)
    outcome.update(collector_commit=commit, manifest_sha256=manifest)
    executable, package = bundle / "nodewerk-studio-preview.exe", bundle / "stock-v1.nwp"
    pinned_file(executable, PREVIEW)
    pinned_file(package, stock.WIN_PACKAGE_SHA)
    outcome["stage"] = "hardware_identity"
    rows = adapters()
    private["dxgi"] = rows
    physical = private.setdefault("physical", {})
    adapter, host = physical_host(rows, physical)
    outcome["stage"] = "capture"
    with tempfile.TemporaryDirectory(prefix="nw144-rtx-") as directory:
        work = Path(directory).resolve()
        preview, payload = work / executable.name, work / package.name
        shutil.copyfile(executable, preview)
        shutil.copyfile(package, payload)
        pinned_file(preview, PREVIEW)
        pinned_file(payload, stock.WIN_PACKAGE_SHA)
        observation = session([str(preview), "--package", payload.name], work, adapter, private=private)
        pinned_file(preview, PREVIEW)
        pinned_file(payload, stock.WIN_PACKAGE_SHA)
    if any(observation["adapter"][key] != host[key] for key in ("windows_build", "driver_version")):
        raise ValueError("preview and host Windows/driver identities differ")
    outcome.update(stage="evidence", host=host, **observation)


def run(bundle, receipt):
    private_path = receipt.with_name(receipt.stem + ".private.json")
    if receipt.exists() or private_path.exists():
        raise ValueError("receipt or private evidence already exists")
    private = {}
    outcome = {"format": FORMAT, "artifact_id": 16127509010, "preview_sha256": PREVIEW,
               "package_sha256": stock.WIN_PACKAGE_SHA, "stage": "bundle", "status": "failed"}
    with receipt.open("x", encoding="utf-8") as output:
        try:
            with private_path.open("x", encoding="utf-8") as raw:
                try:
                    sample(bundle, private, outcome)
                except (ValueError, KeyError, OSError, sp.SubprocessError,
                        stock.Failure, ET.ParseError) as error:
                    private["error"] = str(error)
                    outcome["reason"] = (f"{error.stage}/{error.code}"
                                         if isinstance(error, stock.Failure) else type(error).__name__)
                json.dump(private, raw, indent=2)
                raw.write("\n")
            if outcome["stage"] == "evidence" and "reason" not in outcome:
                outcome.update(stage="complete", status="passed")
        except OSError:
            outcome.update(stage="evidence", status="failed", reason="private_evidence_write")
        finally:
            json.dump(outcome, output, indent=2)
            output.write("\n")
    return outcome["status"] == "passed"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--receipt", type=Path, required=True)
    args = parser.parse_args()
    try:
        if not run(args.bundle.resolve(strict=True), args.receipt):
            sys.exit("NW-144 capture failed. See the sanitized receipt for the failing stage.")
    except (ValueError, OSError) as error:
        sys.exit(f"NW-144 capture failed: {error}")
