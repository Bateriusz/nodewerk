"""Portable validation of native-observation bytes, without native claims."""
from pathlib import Path
from copy import deepcopy
import json
import struct
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"tools/ci"),str(ROOT/"tools")]
import debris_retained_native as observer


def test_asymmetric_rgb_roundtrip_and_png_preserve_original_unorm_codes():
    # Odd channels distinguish RGB packing from grayscale, channel swaps and
    # the incorrect six-bit Bunt mip reduction on the retained-image boundary.
    original=bytes((17,103,251,255,1,7,129,0))
    raw=struct.pack("<8f",*(v/255 for v in original))
    assert observer.recovered_rgba8(raw,2,1)==original
    result=observer.png(original,2,1)
    assert result[:8]==b"\x89PNG\r\n\x1a\n"
    assert struct.unpack_from(">II",result,16)==(2,1)


@pytest.mark.parametrize("value",[float("nan"),float("inf"),-.01,1.01,.5])
def test_bad_presented_output_is_never_promoted_to_capture(value):
    raw=struct.pack("<4f",value,0,0,1)
    with pytest.raises(ValueError,match="channel|UNORM8"):
        observer.recovered_rgba8(raw,1,1)
    with pytest.raises(ValueError,match="wrong extent"):
        observer.recovered_rgba8(raw[:-1],1,1)


def test_existing_preview_ready_protocol_has_no_synthetic_ok_field():
    ready={"event":"ready","package_sha256":"a"*64,"adapter_identity_queried":True,
           "adapter_vendor_id":0x1414,"adapter_device_id":0x8c,"adapter_subsystem_id":0,
           "adapter_luid_low":7,"adapter_luid_high":0,"adapter_is_software":True,
           "driver_version":"10.0.26100.1","windows_build_number":26100}
    assert observer.ready_adapter(ready,"a"*64)=={key:ready[key] for key in observer.ADAPTER_KEYS}
    for changed in ({**ready,"package_sha256":"b"*64},{**ready,"adapter_identity_queried":False},
                    {key:value for key,value in ready.items() if key!="adapter_luid_low"}):
        with pytest.raises(ValueError,match="adapter"):
            observer.ready_adapter(changed,"a"*64)


def test_hosted_reader_reuse_authenticates_build_without_borrowing_draw_result(tmp_path):
    reader=tmp_path/"nodewerk-studio-preview.exe"
    reader.write_bytes(b"unit-test build identity; not executable")
    identity={"bootstrap_sha256":"d"*64,"files":{"dxc.exe":{"sha256":"e"*64}}}
    toolchain=tmp_path/"toolchain.json"
    toolchain.write_text(json.dumps(identity),encoding="utf-8")
    revision,tree="a"*40,"b"*40
    producer={"format":"nodewerk.bunt-raster-native","version":1,"revision":revision,"tree":tree,
              "status":"stopped","phase":"native-capture",
              "reader":{"path":str(reader),"sha256":observer.native_inputs.digest(reader)},
              "toolchain_sha256":observer.native_inputs.digest(toolchain)}
    result=observer.authenticate_reader_build(producer,reader,revision,tree,identity,tmp_path)
    assert result["producer_status"]=="stopped"
    assert result["scope"]=="current stock-reader build only"
    for key,value in (("revision","c"*40),("tree","c"*40),("reader",{}),
                      ("toolchain_sha256","f"*64)):
        changed=deepcopy(producer);changed[key]=value
        with pytest.raises(ValueError,match="reader build"):
            observer.authenticate_reader_build(changed,reader,revision,tree,identity,tmp_path)
    with pytest.raises(ValueError,match="toolchain"):
        observer.authenticate_reader_build(producer,reader,revision,tree,{**identity,"extra":True},tmp_path)
    reader.write_bytes(b"different build")
    with pytest.raises(ValueError,match="executable changed"):
        observer.authenticate_reader_build(producer,reader,revision,tree,identity,tmp_path)


def test_retained_native_stage_remains_selected_after_unrelated_diagnostic_failure():
    import re
    # Match the checked-in workflow's step boundaries, as the existing CI
    # contract tests do. The portable runner installs pytest, not PyYAML.
    workflow=(ROOT/".github/workflows/ci.yml").read_text(encoding="utf-8")
    native=workflow.split("\n  windows-native-proofs:\n",1)[1]
    native=re.split(r"(?m)^  [a-z][a-z0-9-]+:\s*$",native,maxsplit=1)[0]
    [stage]=[step for step in native.split("\n    - ")
             if step.startswith("name: Observe the retained Debris house and fragment receiver\n")]
    [condition]=re.findall(r"(?m)^      if: (.+(?:\n        .+)*)",stage)
    assert "!cancelled()" in condition
    assert "release_samples['debris-village-study']" in condition
    continued=re.findall(r"(?m)^      continue-on-error: (.+)$",stage)
    assert continued in ([],["false"])
    assert "--reader-receipt" in stage and "--expected-revision" in stage
    assert "--persistence" not in stage
