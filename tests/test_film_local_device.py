"""Non-rendering device and shared identity controls for the local film handoff."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import time

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import film_local_device as device
import hardware_evidence_devices as devices
import validation_gpu_telemetry as gpu

TIER = devices.PHYSICAL_DEVICE_TIERS["desktop_ada_representative"]
ROW = dict(index=0, software=False, adapter_name=TIER["representative_model"],
           vendor_id=TIER["vendor_id"], device_id=TIER["device_id"],
           subsystem_id=TIER["vendor_id"], revision=1, adapter_luid="FFFFFFFF:01234567")
PEER = dict(ROW, index=1, adapter_luid="00000000:00000002")
DRIVER = "32.0.16.1088"


def inventory(*rows):
    return dict(format="nw11-adapter-inventory", version=1, status="ok", adapters=list(rows))


def snapshot(row=ROW):
    adapter = {k: row[k] for k in device.ROW_FIELDS}
    features = dict.fromkeys(device.FEATURES)
    features.update(d3d_feature_level="D3D_FEATURE_LEVEL_12_0", highest_shader_model="D3D12_SHADER_MODEL_6_0")
    runtime = dict.fromkeys(device.RUNTIME, "")
    runtime.update(native_architecture="x64",agility_sdk_d3d12core_present=False)
    return dict(format="nw11-capability-snapshot", version=1, status="ok",
                adapter=dict(adapter, dedicated_video_memory_bytes=42),
                adapters=[{"dedicated_video_memory_bytes":42, **{k: row[k] for k in ("vendor_id", "device_id", "index", "adapter_name", "software")}}],
                runtime=runtime, os_build="10.0.26100", driver_version=DRIVER,
                features=features, release_default_adapter_luid=row["adapter_luid"],
                toolchain_identity="nw11-capability-probe/1.0.0/d3d12",
                initialization=dict(status="ok",stage="device_and_capability_query"),
                format_queries={k:dict(hresult=0,support1=0,support2=0) for k in device.QUERIES})


def test_private_choice_zero_binds_original_tuple_before_explicit_capability_checks():
    calls = []

    def probe(*args):
        calls.append(args)
        return inventory(ROW, PEER) if args == ("--adapter-inventory",) else snapshot()

    decision = device.select(probe)
    assert decision["status"] == "choice-required" and len(calls) == 1
    assert decision["choices"]["0"] != decision["choices"]["1"]
    calls.clear()
    result = device.select(probe, index="0", expected=decision["choices"]["0"])
    assert calls == [("--adapter-inventory",), ("--adapter-index", "0"), ("--adapter-luid", ROW["adapter_luid"])]
    assert device.reader_identity(result["snapshot"])["adapter_luid_high"] == -1
    for changed in (inventory(), inventory(dict(PEER,index=0)), inventory(dict(ROW,subsystem_id=1)),
                    inventory(dict(PEER,index=0),dict(ROW,index=1)), inventory(dict(ROW,software=True)),
                    inventory(ROW, dict(ROW,index=1)), inventory(dict(ROW, index=False))):
        with pytest.raises(ValueError):
            device.select(lambda flag: changed, index="0", expected=decision["choices"]["0"])


def test_partial_or_malformed_choice_stops_before_query():
    expected = device.descriptor(ROW)
    for index, value in [(None,expected), ("0",None), ("-1",expected),("00",expected),("0",expected.lower()),
                         ("4294967296",expected),(0,expected),("0",expected+"\n")]:
        with pytest.raises(ValueError):
            device.select(lambda *_: pytest.fail("launched probe"), index=index, expected=value)


def test_explicit_queries_must_confirm_the_same_selected_hardware():
    for key, value in (("adapter_luid",PEER["adapter_luid"]),("revision",7),("device_id",5)):
        for phase in ("--adapter-index", "--adapter-luid"):
            def probe(flag, *args):
                if not args:
                    return inventory(ROW)
                answer = snapshot()
                if phase == flag:
                    answer["adapter"][key] = value
                return answer
            with pytest.raises(ValueError):
                device.select(probe)


def test_optional_observation_loss_preserves_required_hardware(monkeypatch, tmp_path):
    from types import SimpleNamespace
    # The sealed launcher's reduced PATH neither has nor needs PowerShell.
    with monkeypatch.context() as section:
        host = gpu.hardware_host
        section.setattr(host,"os",SimpleNamespace(name="nt",environ={"SystemRoot":r"C:\Windows","PATH":""}))
        def invoke(command,*,timeout,check):
            assert command[0]==r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
            assert timeout==7 and check is False
            return subprocess.CompletedProcess(command,1,"","fixture")
        section.setattr(host,"run_windows_text",invoke)
        assert host.windows_virtualization_probe(timeout=7)["error"]=="fixture"

    from test_nw11_advanced_gpu import _host_observation
    raw = _host_observation(TIER["device_id"])
    raw["nvidia_smi_xml"] = raw["nvidia_smi_xml"].replace("<uuid>", "<product_name>RTX</product_name><uuid>")
    monkeypatch.setattr(gpu, "_system", lambda: tmp_path)
    monkeypatch.setattr(gpu, "_smi_path", lambda _: tmp_path / "smi")
    monkeypatch.setattr(gpu, "_displays", lambda *args: raw["display_devices"])
    monkeypatch.setattr(gpu.hardware_host, "windows_virtualization_probe", lambda **kw: raw["virtualization_probe"])
    calls = []
    def run(path, *args, timeout):
        calls.append(path.name)
        assert 0 < timeout <= 20
        if path.name == "powercfg.exe":
            if failure == "power":
                raise OSError("no plan")
            return raw["power_plan" if args[0] == "/getactivescheme" else "pcie_power"]
        return raw["nvidia_smi_xml"] if path.name == "smi" else json.dumps(raw["cim"])
    def profiles(*args):
        if failure == "profiles":
            raise OSError("no NVAPI")
        return raw["nvidia_power_profiles"]
    monkeypatch.setattr(gpu, "_run", run)
    monkeypatch.setattr(gpu, "_isolated_profiles", profiles)
    for failure in ("none","power","profiles"):
        calls.clear()
        saved = []
        rec = gpu.observe_physical_identity(tmp_path, applications=gpu.MEASURED_APPLICATIONS,
             deadline=time.monotonic()+20, checkpoint=lambda x: saved.append(copy.deepcopy(x)))
        assert calls.count("smi") == 1 and calls.index("smi") < calls.index("powercfg.exe")
        assert saved[3]["raw"] == {key: raw[key] for key in gpu.IDENTITY_FIELDS}
        assert rec["raw"]["nvidia_smi_xml"] == raw["nvidia_smi_xml"]
        actual = gpu.physical_identity(rec, ROW, driver=DRIVER, applications=gpu.MEASURED_APPLICATIONS)
        assert (actual["qualification"] is not None) == (failure == "none")
        assert bool(actual["errors"]) == (failure != "none")
    for key in gpu.IDENTITY_FIELDS:
        broken = copy.deepcopy(rec)
        del broken["raw"][key]
        with pytest.raises(ValueError):
            gpu.physical_identity(broken, ROW, driver=DRIVER, applications=gpu.MEASURED_APPLICATIONS)
    xml = rec["raw"]["nvidia_smi_xml"]
    repeated = xml[xml.index("<gpu>"):xml.index("</gpu>")+6]
    for key,value in (("display_devices",[]),("virtualization_probe",{"available":False}),
                      ("nvidia_smi_xml",xml.replace("</gpu>","</gpu>"+repeated))):
        broken = copy.deepcopy(rec)
        broken["raw"][key] = value
        with pytest.raises(ValueError):
            gpu.physical_identity(broken,ROW,driver=DRIVER,applications=gpu.MEASURED_APPLICATIONS)
    for field in ("subsystem_id", "vendor_id"):
        with pytest.raises(ValueError):
            gpu.physical_identity(rec,dict(ROW,**{field: 2}),driver=DRIVER,applications=gpu.MEASURED_APPLICATIONS)
    with pytest.raises(ValueError,match="drivers"):
        gpu.physical_identity(rec, ROW, driver="32.0.16.1087", applications=gpu.MEASURED_APPLICATIONS)
    rec["raw"]["nvidia_smi_xml"] = raw["nvidia_smi_xml"].replace(">None<",">virtualized<")
    with pytest.raises(ValueError,match="virtualization"):
        gpu.physical_identity(rec, ROW, driver=DRIVER, applications=gpu.MEASURED_APPLICATIONS)


def test_nvapi_child_timeout_does_not_block_collection(monkeypatch, tmp_path):
    # The real isolated interpreter imports a hanging synthetic driver query.
    path = tmp_path / "validation_gpu_telemetry.py"
    path.write_text("import time; time.sleep(20)", encoding="utf-8")
    monkeypatch.setattr(gpu, "__file__", str(path))
    with pytest.raises(subprocess.TimeoutExpired):
        gpu._isolated_profiles(tmp_path, (device.READER,), .25)
