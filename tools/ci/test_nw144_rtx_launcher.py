"""Portable protocol regression launched by the exact Windows handoff entry point."""
import json
import os
from pathlib import Path
import struct
import subprocess as sp
import sys
import tempfile
import time
from unittest.mock import patch

import nw144_rtx as collector

ADAPTER = {"vendor": 0x10DE, "device": 0x2C05, "subsystem": 0x123410DE,
           "high": 0xFFFFFFFF, "low": 10, "flags": 0}
IDENTITY = {"adapter_vendor_id": ADAPTER["vendor"], "adapter_device_id": ADAPTER["device"],
            "adapter_subsystem_id": ADAPTER["subsystem"], "adapter_luid_high": -1,
            "adapter_luid_low": ADAPTER["low"], "adapter_identity_queried": True,
            "adapter_is_software": False, "package_sha256": collector.stock.WIN_PACKAGE_SHA,
            "driver_version": "32.0.15.9999", "windows_build_number": 26100}


def fixture(mode):
    args = sys.argv
    assert "--allow-software-adapter" not in args
    assert os.environ["NODEWERK_ADAPTER_LUID"] == "FFFFFFFF:0000000A"
    assert args[args.index("--width") + 1] == "1920"
    assert args[args.index("--height") + 1] == "1080"
    capture = Path(args[args.index("--capture-dir") + 1])
    stats = Path(args[args.index("--stats-json") + 1])

    def send(event, **fields):
        print(json.dumps({"event": event, **fields}), flush=True)

    if mode == "hang":
        sp.Popen([sys.executable, "-c", "import time; time.sleep(20)"], stdin=sp.DEVNULL)
        Path("descendant-started").touch()
        sys.stdin.read()
        return
    print(f"NODEWERK_SELECTED_ADAPTER_LUID={os.environ['NODEWERK_ADAPTER_LUID']}",
          file=sys.stderr, flush=True)
    send("ready", **{**IDENTITY, "adapter_is_software": mode == "software"})
    for index, tick in enumerate(collector.stock.TICKS, 1):
        assert input() == f"render {tick}"
        pixel = struct.pack("<ffff", 0.125 if mode != "nan" else float("nan"), 0.5, 0.75, 1)
        with (capture / f"tick_{tick}.rgba32f").open("xb") as frame:
            for _ in range(1080):
                frame.write(pixel * 1920)
        stats.write_text(json.dumps({**IDENTITY, "width": 1920, "height": 1080,
                                     "fence_retired": mode != "fence", "session_renders": index,
                                     "frames_rendered": index}), encoding="utf-8")
        send("rendered", capture=True, stats=True, ok=True, exit_code=0, tick=tick)
    assert input() == "quit"
    send("shutdown", ok=True, fence_retired=True, session_renders=2)
    if mode == "exit":
        sys.exit(7)
    if mode == "trailing":
        print("unexpected output", flush=True)


def cuda_evidence_test():
    c = collector.c
    bus = "0000:01:00.0"
    for returned_bus, node_mask in ((bus, 1), ("0000:02:00.0", 1), (bus, 2)):
        class Driver:
            cuInit = staticmethod(lambda _flags: 0)

            @staticmethod
            def cuDeviceGetByPCIBusId(out, address):
                assert address == bus.encode("ascii")
                out._obj.value = 7
                return 0

            @staticmethod
            def cuDeviceGetPCIBusId(buffer, size, device):
                assert device.value == 7 and size == len(buffer)
                buffer.value = returned_bus.encode("ascii")
                return 0

            @staticmethod
            def cuDeviceGetLuid(out, mask, device):
                assert device.value == 7
                out._obj.high = -1
                out._obj.low = 10
                mask._obj.value = node_mask
                return 0

        raw = {}
        with patch.object(c, "WinDLL", return_value=Driver(), create=True):
            if returned_bus == bus and node_mask == 1:
                collector.cuda_adapter(bus, raw)
            else:
                try:
                    collector.cuda_adapter(bus, raw)
                except ValueError:
                    pass
                else:
                    raise AssertionError("CUDA PCI or node mismatch accepted")
        assert raw["requested_pci_bus"] == bus and raw["observed_pci_bus"] == returned_bus
        assert (raw["high"], raw["low"], raw["node_mask"]) == (0xFFFFFFFF, 10, node_mask)
        assert raw["api_status"] == dict.fromkeys(
            ("cuInit", "cuDeviceGetByPCIBusId", "cuDeviceGetPCIBusId", "cuDeviceGetLuid"), 0)


def windows_driver_test():
    actual = {"VendorID": "0x10DE", "DeviceID": "0x2C05", "SubSysID": "0x89F61043",
              "DriverVersion": "32.0.16.1088", "DriverModel": "WDDM 3.2"}
    other = {**actual, "DriverVersion": "11.1.45.729"}
    other_pci = {**actual, "SubSysID": "0x00000000"}
    for rows in ([actual, other, other_pci], [other, actual, actual]):
        assert collector.corroborate_windows_driver(rows, 0x89F61043, "610.88") == (
            "32.0.16.1088", "WDDM 3.2")
    for rows in ([other, other_pci], [actual, {**actual, "DriverVersion": "11.1.16.1088"}],
                 [actual, {**actual, "DriverModel": "WDDM 3.1"}],
                 [{**actual, "DriverModel": "Unknown"}]):
        try:
            collector.corroborate_windows_driver(rows, 0x89F61043, "610.88")
        except ValueError:
            pass
        else:
            raise AssertionError("missing, conflicting or invalid Windows driver accepted")


def self_test():
    windows_driver_test()
    cuda_evidence_test()
    assert collector.pinned_adapter([ADAPTER]) == ADAPTER
    try:
        collector.pinned_adapter([ADAPTER, ADAPTER])
    except ValueError:
        pass
    else:
        raise AssertionError("ambiguous device accepted")

    other = {**ADAPTER, "low": ADAPTER["low"] + 1}
    expected = (ADAPTER["high"], ADAPTER["low"], ADAPTER["subsystem"])
    assert collector.pinned_adapter([other, ADAPTER], expected) == ADAPTER
    assert collector.pinned_adapter([ADAPTER, other], expected) == ADAPTER
    assert collector.pci_bus_id("00000000:01:0A.0") == "0000:01:0a.0"
    assert collector.pci_bus_id("0000:01:00.0") == "0000:01:00.0"
    for rows, identity in (
        ([other, ADAPTER], (expected[0], expected[1] + 2, expected[2])),
        ([other, ADAPTER], (expected[0], expected[1], 0)),
        ([ADAPTER, {**ADAPTER, "device": 0}], expected),
        ([{**ADAPTER, "flags": 2}, other], expected),
    ):
        try:
            collector.pinned_adapter(rows, identity)
        except ValueError:
            pass
        else:
            raise AssertionError("ambiguous or unqualified CUDA/DXGI binding accepted")
    for bus in ("00010000:01:00.0", "0000:01:20.0", "0000:01:00.8", None):
        try:
            collector.pci_bus_id(bus)
        except ValueError:
            pass
        else:
            raise AssertionError("invalid NVIDIA PCI address accepted")

    initial = os.environ.get("NODEWERK_ADAPTER_LUID")
    for mode in ("good", "software", "fence", "nan", "exit", "trailing", "hang"):
        with tempfile.TemporaryDirectory(prefix="nw144-selftest-") as directory:
            work = Path(directory)
            started = time.monotonic()
            private = {}
            try:
                result = collector.session(
                    [sys.executable, "-B", str(Path(__file__).resolve()), "--fixture", mode],
                    work, ADAPTER, private=private, **({"deadline": {**collector.stock.OPERATION, "startup": 2}}
                                     if mode == "hang" else {}))
            except (ValueError, collector.stock.Failure, sp.TimeoutExpired):
                if mode == "good":
                    raise
                for fixture, key in {"software": "ready", "fence": "stats_0", "exit": "shutdown"}.items():
                    if fixture == mode:
                        assert private.get(key), f"missing rejected raw evidence: {key}"
                if mode == "exit":
                    assert private["exit_code"] == 7 and private["trailing_stdout"] == ""
                if mode == "trailing":
                    assert private["exit_code"] == 0 and private["trailing_stdout"].strip() == "unexpected output"
                if mode == "hang":
                    assert (work / "descendant-started").is_file()
                    assert time.monotonic() - started < 12, "child retained the capture pipe"
            else:
                assert mode == "good", f"{mode}: unexpectedly accepted"
                assert [frame["tick"] for frame in result["frames"]] == [0, 1200]
                assert sum(frame["bytes"] for frame in result["frames"]) == 66_355_200
                assert not list((work / "frames").iterdir()) and not (work / "stats.json").exists()
    assert os.environ.get("NODEWERK_ADAPTER_LUID") == initial
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "tampered.nwp"
        path.write_bytes(b"tamper")
        try:
            collector.pinned_file(path, collector.stock.WIN_PACKAGE_SHA)
        except ValueError:
            pass
        else:
            raise AssertionError("tampered package accepted")
    with tempfile.TemporaryDirectory() as directory:
        bundle = Path(directory)
        hashes = {}
        for name in sorted(collector.BUNDLE_FILES):
            path = bundle / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"fixture")
            hashes[name] = collector.stock.file_sha(path)
        manifest = bundle / "manifest.json"
        manifest.write_text(json.dumps({"commit": "a" * 40, "files": hashes}), encoding="utf-8")
        assert collector.verify_bundle(bundle) == ("a" * 40, collector.stock.file_sha(manifest))
        (bundle / "stock-v1.nwp").write_bytes(b"changed")
        receipt = bundle / "receipt.json"
        assert not collector.run(bundle, receipt)
        failure = json.loads(receipt.read_text(encoding="utf-8"))
        assert failure["status"] == "failed" and failure["stage"] == "bundle"
        assert (bundle / "receipt.private.json").is_file()

        class FailedOnClose:
            def __enter__(self):
                return self

            def write(self, text):
                return len(text)

            def __exit__(self, *exc):
                raise OSError("private close failed")

        original = Path.open
        def file_open(path, *args, **kwargs):
            if path.name == "write-failure.private.json":
                return FailedOnClose()
            return original(path, *args, **kwargs)

        def sample_passed(_bundle, _private, outcome):
            outcome["stage"] = "evidence"

        path = bundle / "write-failure.json"
        with patch.object(Path, "open", file_open), patch.object(collector, "sample", sample_passed):
            assert not collector.run(bundle, path)
        assert json.loads(path.read_text(encoding="utf-8"))["reason"] == "private_evidence_write"
    if os.name == "nt":
        rows = collector.adapters()
        assert rows, "Windows DXGI enumeration produced no adapter"
        assert len({(row["high"], row["low"]) for row in rows}) == len(rows)
    print("NW144_RTX_SELFTEST=PASS")


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--fixture":
        fixture(sys.argv[2])
    else:
        self_test()
