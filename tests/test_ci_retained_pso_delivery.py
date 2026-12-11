"""Portable contracts for NW-191 result/geometry and diagnostic workflow."""
from pathlib import Path
import struct
import sys
import zipfile
import json
import hashlib
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"tools/ci"),str(ROOT/"tools")]
import retained_pso_reference as ref
import retained_pso_collect as collect
import retained_pso_process as process

def geometry():
    rows=struct.pack("<8f",1,2,3,0,1,0,.25,.5)
    return rows+struct.pack("<I",0),b"\0"

def test_retained_pso_reference_detects_numeric_and_topology_changes():
    raw,mask=geometry()
    assert ref.compare(raw,raw,mask,neutral=True)["vertices"]==1
    for change in (struct.pack("<f",float("nan"))+raw[4:],raw[:-4]+struct.pack("<I",1),
                   struct.pack("<f",8)+raw[4:],raw[:12]+struct.pack("<f",1)+raw[16:]):
        with pytest.raises(ValueError):ref.compare(change,raw,mask,neutral=True)
    with pytest.raises(ValueError):ref.compare(raw,raw,b"\1",neutral=True)
    with pytest.raises(ValueError):ref.check_words(b"\1\0\0\0",b"\0"*4)

def test_retained_pso_native_events_do_not_copy_raw_fields(tmp_path):
    p=tmp_path/"raw"
    p.write_bytes(b'local user path C:\\private\\test\nNW191 {"event":"completed"}\n'
                  b'NW191 {"event":"completed","path":"private"}\n'
                  b'NW191 {"event":"payload","ordinal":1,"operation":"compute","id":2,"root":3,"bytes":4,"sha256":"not-a-digest"}\n'
                  b'NW191 {"event":"unsupported","reason":"local user"}\n')
    assert collect.events(p)==[{"event":"completed"}]

def test_retained_pso_original_failure_sanitized():
    raw=b'NW20_GRAPHICS_ADAPTER=vendor:10DE device:2C05 driver:32.0.16.1088 build:26300\n'
    raw+=b'NW_PLAYER_DIAGNOSTICS=[{"code":"compute_pso_failed","stage":"init.create_pipeline","required_value":"112","observed_value":"HRESULT=0x8007000E device_removed=0x00000000","message":"private path"}]\n'
    result=collect.original_diagnostics(raw)
    assert result["failure"]=={"code":"compute_pso_failed","shader":112,"hr":0x8007000e,"removed":0,"stage":"init.create_pipeline"}
    assert "private" not in json.dumps(result)

def test_retained_pso_result_path_and_duplicate_json_rejection():
    for path in ("../escape","a/../b","C:/abs","a\\b","/abs","a//b"):
        with pytest.raises(ValueError):collect.path_name(path)
    with pytest.raises(ValueError):collect.json_object(b'{"x":1,"x":2}')
    assert collect.path_name("blobs/a.dxil")=="blobs/a.dxil"

def test_retained_pso_batch_workflow_keeps_explicit_branch_and_read_only_roles():
    text=(ROOT/".github/workflows/diagnostic-artifacts.yml").read_text()
    assert "retained-pso-batch-v1" in text
    assert "workflow_dispatch:" in text and "\n  pull_request:" not in text
    batch=text.split("  retained-pso-batch:",1)[1]
    assert batch.index("id: authorize")<batch.index("actions/checkout")<batch.index("actions/windows-build")
    assert "actions: read" in batch and "persist-credentials: false" in batch
    assert "fetch-depth: 0" in batch and "timeout-minutes: 60" in batch
    assert "powershell.exe -NoProfile" in batch
    assert "retained_pso_build.py verify" in batch
    assert "retained_pso_delivery.py readback" in batch
