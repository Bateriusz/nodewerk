"""Portable controls use generated records and private process doubles only."""
import json
from pathlib import Path
import subprocess
import sys
import time
import zipfile

import pytest

from test_film_local_device import ROW, PEER, inventory, snapshot
import film_local as local


def test_private_archive_alias_link_and_budget_rejected_before_extraction(tmp_path):
    for index,name in enumerate(("../bad","abs/../a","COM5.txt","a\\evil","x:b","a /b","A/next","a","link")):
        path = tmp_path / f"{index}.zip"
        with zipfile.ZipFile(path,"x") as z:
            z.writestr("a/one",b"foo")
            info = zipfile.ZipInfo(name)
            if name == "link":
                info.external_attr = 0o120777 << 16
            z.writestr(info,b"bar")
        target = tmp_path / "out"
        with pytest.raises(ValueError):
            local.extract(path,target,time.monotonic()+1,private=True)
        assert not target.exists()
    with pytest.raises(TimeoutError):
        local.remaining(time.monotonic()-1)


def test_plain_player_requires_every_cue_and_natural_endpoint(tmp_path):
    row = dict(clips=[dict(label="first",begin=0,end=10),dict(label="second",begin=10,end=20)],
               presentation_end=30,score_end=20,audio_version=2,score_sha256="b"*64)
    (tmp_path/"stderr.bin").write_text("NODEWERK_SELECTED_ADAPTER_LUID="+ROW["adapter_luid"]+"\n")
    lines = ['NW20_PRESENTED_CUE=cue:0 name:"first" tick:0',
             'NW20_AUDIO_FORMAT=NWAS2 NW20_SCORE_SHA256='+"b"*64,
             'NW20_PRESENTED_CUE=cue:1 name:"second" tick:11',
             'NW20_PRESENTED_CUE=cue:2 name:"coda" tick:20',
             'NW20_PLAYBACK=natural tick:31 visible_cues:2 coda:1 presentation_end_tick:30 closing_caption_presented:0',
             'NW20_LAST_CUE=1 AUDIO_UNDERRUNS=0 AUDIO_CLOCK_DISCONTINUITIES=0']
    path = tmp_path / "stdout.bin"
    raw = "\n".join(lines)
    path.write_text(raw)
    assert local.playback_record(tmp_path,row,snapshot()) == dict(end=31,ticks=[0,11,20])
    for key, value in [(lines[2],""),("tick:11","tick:20"),("natural","window_closed"),("NWAS2","NWAS3"),
                       ("UNDERRUNS=0","UNDERRUNS=1"), ("tick:31","tick:29"), ("CUE=1","CUE=2")]:
        path.write_text(raw.replace(key,value))
        with pytest.raises(ValueError):
            local.playback_record(tmp_path,row,snapshot())


def test_first_hardware_failure_stops_pipe_and_preserves_terminal_output(tmp_path, monkeypatch):
    (tmp_path / "bin").mkdir()
    reader = tmp_path / "bin" / local.device.READER
    reader.write_bytes(b"reader")
    folder = tmp_path / "pair/stock"
    folder.mkdir(parents=True)
    (folder/"scene.nwp").write_bytes(b"stock")
    real_child = subprocess.Popen
    calls = []
    def launch(argv, **kwargs):
        calls.append(argv)
        assert len(calls) == 1 and "--allow-software-adapter" not in argv and "--validation" not in argv
        assert kwargs["env"]["NODEWERK_ADAPTER_LUID"] == ROW["adapter_luid"]
        ready = dict(local.device.reader_identity(snapshot()),event="ready",adapter_identity_queried=True,
                     package_sha256=local.sha(folder/"scene.nwp"))
        if wrong:
            ready["adapter_luid_low"] += 1
        code = ("import sys;print("+repr(json.dumps(ready))+",flush=True);"
                "print('request='+input(),file=sys.stderr,flush=True);"
                "print('terminal',file=sys.stderr,flush=True);sys.exit(3)")
        return real_child([sys.executable,"-c",code],**kwargs)
    monkeypatch.setattr(subprocess,"Popen", launch)
    for wrong in (True,False):
        calls.clear()
        record = dict(sessions=[], frames_submitted=0,frames_captured=0)
        dest = tmp_path / str(wrong)
        dest.mkdir()
        with pytest.raises(ValueError):
            local.run_pair(tmp_path,dest,snapshot(),record,time.monotonic()+6)
        assert len(calls) == 1 and record["sessions"][0]["return_code"] == 3
        assert record["frames_submitted"] == int(not wrong) and record["frames_captured"] == 0
        assert not (dest/"selected").exists()
        lines = (dest/"stock/stderr.log").read_text().splitlines()
        assert lines == ["request="+("quit" if wrong else "render 540000"),"terminal"]


def test_choice_only_pass_seals_fresh_outputs_without_reader(tmp_path,monkeypatch,capsys):
    root = tmp_path / "packet"
    (root/"tools").mkdir(parents=True)
    template = local.HERE / "launch-template.ps1.in"
    (root/"tools"/template.name).write_bytes(template.read_bytes())
    (root/"run-local.ps1").write_bytes(b"launcher")
    launches = []
    def probe(root,output,deadline,*args):
        launches.append(args)
        return inventory(ROW,PEER)
    monkeypatch.setattr(local,"probe_call",probe)
    doc = dict(source="a"*40,tree="b"*40,run="42",attempt="2")
    doc["files"] = local.files(root,local.INDEX,time.monotonic()+1)
    for i in range(2):
        assert local.collect(root,doc,dict(index="a"*64,archive="b"*64),[None,None]) == 3
        lines = [line for line in capsys.readouterr().out.splitlines() if line.startswith("& {")]
        assert len(lines) == 2 and lines[0].endswith("-AdapterIndex '0' -ExpectedAdapter '"+
                                                  local.device.descriptor(ROW)+"'")
        assert "a"*64 in lines[0] and "b"*64 in lines[0] and local.sha(root/"run-local.ps1") in lines[0]
    assert len(list(tmp_path.glob("private-result-*.zip"))) == 2
    assert launches == [("--adapter-inventory",)] * 2
    for name in ("tools/launch-template.ps1.in","run-local.ps1"):
        path = root/name
        before = path.read_bytes()
        path.write_text("Write-Output 'UNINDEXED_TEMPLATE'")
        assert local.collect(root,doc,dict(index="a"*64,archive="b"*64),[None,None]) == 1
        output = capsys.readouterr().out
        assert "UNINDEXED_TEMPLATE" not in output and "-AdapterIndex" not in output
        path.write_bytes(before)


def test_all_probe_budgets_and_optional_expiry_leave_required_identity_usable(monkeypatch,tmp_path):
    from test_nw11_advanced_gpu import _host_observation
    observed = _host_observation(ROW["device_id"])
    observed["nvidia_smi_xml"] = observed["nvidia_smi_xml"].replace("<uuid>", "<product_name>RTX</product_name><uuid>")
    required = {key:observed[key] for key in local.gpu.IDENTITY_FIELDS}
    clock, calls = [0.], []
    monkeypatch.setattr(local.time,"monotonic",lambda:clock[0])
    def probe(root,dest,end,*args):
        clock[0]+=30
        return inventory(ROW) if len(args)==1 else snapshot()
    def telemetry(*args,deadline,checkpoint,**kwargs):
        assert deadline <= 215 and clock[0]==90
        clock[0] = deadline+.25
        record = {"raw":required,"errors":dict.fromkeys(local.gpu.OPERATING_FIELDS,"timeout")}
        checkpoint(record)
        return record
    def gallery(*args):
        calls.append("gallery")
        raise ValueError("fixture stop before render")
    monkeypatch.setattr(local,"probe_call",probe)
    monkeypatch.setattr(local.gpu,"observe_physical_identity",telemetry)
    monkeypatch.setattr(local,"run_pair",gallery)
    doc = dict(source="a"*40,tree="b"*40,run="42",attempt="2")
    assert local.collect(tmp_path/"packet",doc,dict(index="a"*64,archive="b"*64),[None,None])==1
    assert calls==["gallery"]
    record=local.read(next(tmp_path.glob("private-result-*/observation.json")))
    assert record["failure"]["phase"]=="gallery" and record["identity"]["qualification"] is None
