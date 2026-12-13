"""Private DXGI inventory, operator choice and Common RTX capability binding."""
from __future__ import annotations

import re
from typing import Any

import hardware_evidence_devices as devices

INVENTORY_FLAG = "--adapter-inventory"
LUID = re.compile(r"[0-9A-F]{8}:[0-9A-F]{8}")
IDENTITY = re.compile(LUID.pattern + r"-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{8}-[0-9A-F]{8}")
WIDTHS = {"vendor_id": 4, "device_id": 4, "subsystem_id": 8, "revision": 8}
ROW_FIELDS = {"adapter_luid", "adapter_name", *WIDTHS}
NVIDIA = {device["vendor_id"] for device in devices.PHYSICAL_DEVICE_TIERS.values()
          if device["representative_model"].startswith("NVIDIA ")}
READER = "nodewerk-studio-preview.exe"


def need(condition, reason):
    if not condition:
        raise ValueError(reason)


def descriptor(row):
    need(type(row) is dict and type(row.get("adapter_name")) is str and
         type(row.get("adapter_luid")) is str and LUID.fullmatch(row["adapter_luid"]),
         "missing DXGI descriptor or canonical LUID")
    values = [row["adapter_luid"]]
    for key, width in WIDTHS.items():
        number = row.get(key)
        need(type(number) is int and 0 <= number < 16**width, "invalid " + key)
        values.append(f"{number:0{width}X}")
    return "-".join(values)


def inventory(document):
    need(type(document) is dict and set(document) == {"format", "version", "status", "adapters"}
         and document["format"] == "nw11-adapter-inventory" and type(document["version"]) is int
         and document["version"] == 1 and document["status"] == "ok" and type(document["adapters"]) is list,
         "unexpected adapter inventory")
    candidates = {}
    seen = set()
    for index, row in enumerate(document["adapters"]):
        identity = descriptor(row)
        need(set(row) == ROW_FIELDS | {"index", "software"} and type(row["software"]) is bool
             and type(row["index"]) is int and row["index"] == index <= 0xffffffff,
             "malformed adapter inventory row")
        if row["software"]:
            continue
        need(row["adapter_luid"] not in seen, "duplicate hardware LUID")
        seen.add(row["adapter_luid"])
        if row["vendor_id"] in NVIDIA and "RTX" in row["adapter_name"].upper():
            candidates[str(index)] = identity
    return candidates


def validate_choice(index, expected):
    if index is None and expected is None:
        return
    need(type(index) is str and re.fullmatch("0|[1-9][0-9]{0,9}", index) and int(index) <= 0xffffffff
         and type(expected) is str and IDENTITY.fullmatch(expected), "invalid index or missing descriptor")


QUERIES = ("DXGI_FORMAT_R8G8B8A8_UNORM", "DXGI_FORMAT_R32G32B32A32_FLOAT",
           "DXGI_FORMAT_R32_UINT", "DXGI_FORMAT_D32_FLOAT")
FEATURES = ("d3d_feature_level", "resource_binding_tier", "resource_heap_tier", "highest_shader_model",
            "highest_shader_model_mesh", "highest_shader_model_ray", "mesh_shader_tier", "raytracing_tier")
RUNTIME = ("native_architecture","display_mode","d3d12_dll_version","dxgi_dll_version")


def _admit(document: dict[str, Any], row):
    need(set(document) == {"format","version","status","adapters","adapter","release_default_adapter_luid",
                           "driver_version","os_build","toolchain_identity","runtime","features",
                           "format_queries","initialization"}
         and document["toolchain_identity"] == "nw11-capability-probe/1.0.0/d3d12"
         and document["initialization"] == dict(status="ok",stage="device_and_capability_query")
         and set(document["features"]) == set(FEATURES)
         and set(document["runtime"]) == {*RUNTIME, "agility_sdk_d3d12core_present"}
         and all(type(document["runtime"][k]) is str for k in RUNTIME)
         and type(document["runtime"]["agility_sdk_d3d12core_present"]) is bool
         and set(document["format_queries"]) == set(QUERIES)
         and all(set(v) == {"hresult","support1","support2"} and all(type(n) is int for n in v.values())
                 for v in document["format_queries"].values()), "invalid capability snapshot")
    need(type(document["adapters"]) is list and all(
         set(item) == {"index","adapter_name","vendor_id","device_id","dedicated_video_memory_bytes","software"}
         and type(item["software"]) is bool and type(item["adapter_name"]) is str and item["index"] == i
         and all(type(item[k]) is int and item[k] >= 0 for k in
                 ("index","vendor_id","device_id","dedicated_video_memory_bytes"))
         for i,item in enumerate(document["adapters"])), "invalid capability enumeration")
    need(document.get("format") == "nw11-capability-snapshot" and type(document.get("version")) is int
         and document["version"] == 1 and document.get("status") == "ok", "capability query failed")
    selected = document["adapter"]
    need(set(selected) == ROW_FIELDS | {"dedicated_video_memory_bytes"}
         and type(selected["dedicated_video_memory_bytes"]) is int
         and descriptor(selected) == descriptor(row) and selected["adapter_name"] == row["adapter_name"],
         "probe selected a different adapter")
    indexed = document["adapters"][row["index"]]
    need(indexed["software"] is False and all(type(indexed[k]) is type(row[k]) and indexed[k] == row[k]
         for k in ("vendor_id", "device_id", "index", "adapter_name")), "probe enumeration changed")
    features = document["features"]
    need(features["d3d_feature_level"] in ("D3D_FEATURE_LEVEL_12_0","D3D_FEATURE_LEVEL_12_1","D3D_FEATURE_LEVEL_12_2")
         and re.fullmatch(r"D3D12_SHADER_MODEL_6_[0-9]+", features["highest_shader_model"] or ""),
         "Common requires observed FL12_0 and SM6_0")
    os_build = document["os_build"]
    need(document["runtime"]["native_architecture"] == "x64" and re.fullmatch(r"10[.]0[.][0-9]+", os_build)
         and int(os_build.split(".")[2]) >= 22000 and re.fullmatch(r"[0-9]+(?:[.][0-9]+){3}", document["driver_version"]),
         "unverified x64 Windows 11 build or DXGI driver")


def select(probe, *, index=None, expected=None):
    """Use for both actual probes and independent ordered transcript replay."""
    validate_choice(index, expected)
    document = probe(INVENTORY_FLAG)
    choices = inventory(document)
    need(choices, "no NVIDIA RTX hardware candidate")
    if index is None:
        if len(choices) > 1:
            return {"status": "choice-required", "choices": choices}
        index, expected = next(iter(choices.items()))
    need(choices.get(index) == expected, "stale adapter index or identity")
    row = document["adapters"][int(index)]
    by_index = probe("--adapter-index", index)
    _admit(by_index, row)
    by_luid = probe("--adapter-luid", row["adapter_luid"])
    _admit(by_luid, row)
    need(all(by_index[k] == by_luid[k] for k in ("adapter", "features", "driver_version", "os_build")),
         "adapter capability or driver changed")
    return {"status": "queried", "index": index, "identity": expected, "snapshot": by_luid}


def reader_identity(snapshot):
    selected = snapshot["adapter"]
    hi, lo = (int(x, 16) for x in selected["adapter_luid"].split(":"))
    return {"adapter_vendor_id": selected["vendor_id"], "adapter_device_id": selected["device_id"],
            "adapter_subsystem_id": selected["subsystem_id"],
            "adapter_luid_low": lo, "adapter_luid_high": hi if hi < 2**31 else hi - 2**32,
            "adapter_is_software": False, "driver_version": snapshot["driver_version"],
            "windows_build_number": int(snapshot["os_build"].split(".")[2])}
