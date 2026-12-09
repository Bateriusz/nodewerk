#!/usr/bin/env python3
"""Read-only NW-51 host probes. No build environment or driver settings are changed."""
from __future__ import annotations

import ctypes as C
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import uuid
import xml.etree.ElementTree as ET

from hardware_evidence_devices import PHYSICAL_DEVICE_TIERS
from hardware_evidence_host import (
    evaluate_physical_virtualization_probe, parse_pci_hex, run_windows_text,
    windows_virtualization_probe,
)
from nw51_bundle import require
from verify_nw01 import _format_nvidia_driver_version
from validation_gpu_telemetry import read_driver_dword_profiles

GPU = PHYSICAL_DEVICE_TIERS["desktop_blackwell_representative"]
U32 = C.c_uint32
HANDLE = C.c_void_p


def ps_json(script):
    command = "$ErrorActionPreference='Stop';[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false);" + script
    result = run_windows_text(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                              timeout=45, check=True)
    return json.loads(result.stdout)


def reconcile_nvidia_identity(xml, videos):
    """Admit one nonvirtualized local NVIDIA device, cross-checked with CIM."""
    document = ET.fromstring(xml)
    gpus = document.findall("gpu")
    require(len(gpus) == 1, "Ambiguous NVIDIA adapter enumeration")
    gpu = gpus[0]
    name = gpu.findtext("product_name", "").strip()
    driver = document.findtext("driver_version", "").strip()
    pci = gpu.findtext("pci/pci_bus_id", "").strip()
    packed_id = gpu.findtext("pci/pci_device_id", "").strip()
    subsystem = parse_pci_hex(gpu.findtext("pci/pci_sub_system_id", ""))
    gpu_uuid = gpu.findtext("uuid", "").strip()
    modes = [node.text.strip().casefold() for path in
             ("gpu_virtualization_mode/virtualization_mode", "virtualization_mode")
             for node in gpu.findall(path) if node.text and node.text.strip()]
    require(modes and all(mode == "none" for mode in modes),
            "NVIDIA GPU virtualization mode is missing or not None")
    require(name.casefold() == GPU["representative_model"].casefold()
            and parse_pci_hex(packed_id) == (GPU["device_id"] << 16 | GPU["vendor_id"])
            and 0 < subsystem <= 0xFFFFFFFF
            and re.fullmatch(r"[0-9]{3}\.[0-9]{2}", driver)
            and re.fullmatch(r"[0-9a-fA-F]{4,8}:[0-9a-fA-F]{2}:[0-9a-fA-F]{2}\.[0-7]", pci)
            and re.fullmatch(r"GPU-[0-9a-fA-F-]{36}", gpu_uuid)
            and uuid.UUID(gpu_uuid[4:]).int not in (0, (1 << 128) - 1),
            "Unexpected RTX 5070 Ti identity or driver")
    require(isinstance(videos, list) and len(videos) == 1, "Ambiguous NVIDIA display controller")
    video = videos[0]
    pnp = video["PNPDeviceID"]
    match = re.search(r"VEN_([0-9a-f]{4})&DEV_([0-9a-f]{4})&SUBSYS_([0-9a-f]{8})(?:&|\\|$)", pnp, flags=re.I)
    require(video["Name"].casefold() == name.casefold() and match is not None
            and int(match.group(1), 16) == GPU["vendor_id"] and int(match.group(2), 16) == GPU["device_id"]
            and parse_pci_hex(match.group(3)) == subsystem
            and re.fullmatch(r"\d+\.\d+\.\d+\.\d+", video["DriverVersion"])
            and _format_nvidia_driver_version(video["DriverVersion"]) == driver
            and type(video["CurrentRefreshRate"]) is int and video["CurrentRefreshRate"] >= 30,
            "Display controller cannot be bound to the measured NVIDIA device/subsystem/driver/refresh")
    return {
        "gpu_uuid": gpu_uuid, "pci_bus_id": pci.casefold(),
        "vendor_id": GPU["vendor_id"], "device_id": GPU["device_id"],
        "subsystem_id": subsystem, "gpu_virtualization_mode": "None",
        "gpu_model": name, "nvidia_driver_version": driver,
        "wddm_driver_version": video["DriverVersion"], "refresh_hz": video["CurrentRefreshRate"],
    }, video


def physical_host():
    require(os.name == "nt" and C.sizeof(HANDLE) == 8, "NW-51 requires 64-bit Windows on the physical NUC13")
    virtualization = windows_virtualization_probe()
    verdict = evaluate_physical_virtualization_probe(virtualization)
    require(verdict["valid"], "Physical-host probe: " + "; ".join(verdict["reasons"]))
    data = ps_json(
        "$p=Get-CimInstance Win32_ComputerSystemProduct;"
        "$c=@(Get-CimInstance Win32_Processor | ForEach-Object {$_.Name});"
        "$v=@(Get-CimInstance Win32_VideoController | Where-Object {$_.Name -like '*NVIDIA*'} | "
        "Select-Object Name,PNPDeviceID,DriverVersion,CurrentRefreshRate);"
        "$nt=Get-ItemProperty 'HKLM:\\SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion';"
        "[pscustomobject]@{uuid=$p.UUID;cpu=$c;video=$v;"
        "os_build=('10.0.'+$nt.CurrentBuildNumber+'.'+$nt.UBR)}|ConvertTo-Json -Depth 4 -Compress"
    )
    model = " ".join(str(virtualization.get(k, "")) for k in ("model", "product_name", "baseboard_product"))
    require("nuc13" in model.casefold(), "Unexpected physical system model: " + model)
    host_uuid = uuid.UUID(data["uuid"])
    require(host_uuid.int not in (0, (1 << 128) - 1), "Missing unique physical system UUID")
    require(isinstance(data["cpu"], list) and len(data["cpu"]) == 1 and data["cpu"][0].strip(),
            "Ambiguous CPU identity")
    candidates = (Path(os.environ["SystemRoot"]) / "System32/nvidia-smi.exe",
                  Path(os.environ.get("ProgramW6432", "C:/Program Files")) /
                  "NVIDIA Corporation/NVSMI/nvidia-smi.exe")
    smi = next((str(path) for path in candidates if path.is_file()), None) or shutil.which("nvidia-smi.exe")
    require(smi is not None, "NVIDIA driver nvidia-smi is unavailable")
    result = run_windows_text([smi, "-q", "-x"], timeout=20, check=True)
    adapter, video = reconcile_nvidia_identity(result.stdout, data["video"])
    require(re.fullmatch(r"10\.0\.(22[0-9]{3}|26[0-9]{3})\.[0-9]+", data["os_build"]),
            "Unsupported or missing Windows build")
    return {
        "identity": {
            "host_uuid_sha256": hashlib.sha256(host_uuid.bytes).hexdigest(),
            "model": model, **adapter, "os_build": data["os_build"],
            "cpu_model": data["cpu"][0].strip(), "refresh_hz": video["CurrentRefreshRate"],
        },
        "virtualization": virtualization, "physical_verdict": verdict,
        "nvidia_smi": result.stdout, "controller": video,
    }


def power_settings():
    # Use the actual active scheme and PowrProf indices (not localized labels
    # or a guessed default). Record the AC/DC setting and the active supply.
    result = run_windows_text(["powercfg.exe", "/getactivescheme"], timeout=15, check=True)
    match = re.search(r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b", result.stdout, re.I)
    require(match is not None, "Active power scheme GUID was not measured")
    scheme = uuid.UUID(match.group())
    subgroup = uuid.UUID("501a4d13-42af-4429-9fd1-a8218c268e20")
    setting = uuid.UUID("ee12f906-d277-404b-b6da-e5fa1a576df5")
    args = [C.create_string_buffer(item.bytes_le) for item in (scheme, subgroup, setting)]
    dll = C.WinDLL("powrprof.dll", use_last_error=True)
    indices = {}
    for kind in ("AC", "DC"):
        func = getattr(dll, "PowerRead" + kind + "ValueIndex")
        func.argtypes = [HANDLE, HANDLE, HANDLE, HANDLE, C.POINTER(U32)]
        func.restype = U32
        value = U32()
        status = func(None, *[C.cast(x, HANDLE) for x in args], C.byref(value))
        require(status == 0 and value.value in (0, 1, 2), "Unable to measure PCIe ASPM " + kind)
        indices[kind] = value.value

    class PowerStatus(C.Structure):
        _fields_ = [("ac", C.c_ubyte), ("battery", C.c_ubyte), ("percent", C.c_ubyte),
                    ("system", C.c_ubyte), ("seconds", U32), ("full_seconds", U32)]

    power = PowerStatus()
    get_status = C.WinDLL("kernel32", use_last_error=True).GetSystemPowerStatus
    get_status.argtypes = [C.POINTER(PowerStatus)]
    get_status.restype = C.c_int
    require(get_status(C.byref(power)) and power.ac in (0, 1), "Active power supply is unmeasured")
    supply = "AC" if power.ac else "DC"
    names = {0: "Off", 1: "Moderate", 2: "Maximum"}
    return {
        "windows_power_plan": str(scheme) + " | " + result.stdout.strip(),
        "pci_express_link_state_power_management": (
            f"{supply}={names[indices[supply]]}; AC={indices['AC']}; DC={indices['DC']}"
        ),
    }


def nvidia_settings(executables):
    """Reuse the physical telemetry ABI and measured profile fallback for both DWORDs."""
    paths = [exe.resolve() for exe in executables]
    require(paths and len({exe.parent for exe in paths}) == 1
            and len({exe.name for exe in paths}) == len(paths), "Ambiguous fixture deployment")
    system = Path(os.environ["SystemRoot"]) / "System32"
    names = tuple(exe.name for exe in paths)
    power = read_driver_dword_profiles(system, paths[0].parent, names, 0x1057EB71)
    cache = read_driver_dword_profiles(system, paths[0].parent, names, 0x00198FFF)
    require(set(power) == set(cache) == set(names)
            and all(type(row["value"]) is int and row["location"] in range(4)
                    for row in (*power.values(), *cache.values())), "Incomplete NVIDIA driver settings")
    return {name: {"power": power[name], "shader_disk_cache": cache[name]} for name in names}


def benchmark_environment(host, executables):
    settings = nvidia_settings(executables)
    powers = {row["power"]["value"] for row in settings.values()}
    names = {0: "Adaptive", 1: "Prefer maximum performance", 2: "Driver controlled",
             3: "Prefer consistent performance", 4: "Prefer minimum", 5: "Optimal power"}
    require(len(powers) == 1 and next(iter(powers)) in names, "Fixture NVIDIA power policies are ambiguous")
    require(all(row["shader_disk_cache"]["value"] == 1 for row in settings.values()),
            "NVIDIA shader cache is disabled or unmeasured; cannot claim warm priming")
    metadata = {k: v for k, v in host["identity"].items()
                if k in ("gpu_model", "cpu_model", "os_build", "nvidia_driver_version",
                         "wddm_driver_version", "refresh_hz")}
    metadata.update(power_settings(), gpu_architecture=GPU["architecture"],
                    nvidia_power_management_mode=names[next(iter(powers))])
    # Caller assigns warm conditions only after actual successful execution
    # of the same selected binaries. No assertion that a particular cache hit.
    return metadata, settings
