"""Private, read-only replay. No code or executable from the operator return is imported."""
from __future__ import annotations

import argparse
import datetime
import math
from pathlib import Path, PureWindowsPath
import re
import sys
import tempfile
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import film_local as local
from film_local import device, devices, exact, need, pixels, read, sha, shared, source

PROBE_MEMBERS = {"launch.json", "stdout.bin", "stderr.bin"}
SESSION_MEMBERS = {"stdout.jsonl", "stderr.log", "stats.json", "events.json", "commands.jsonl",
                   f"tick_{source.TICK}.rgba32f"}
PHASES = ("preflight", "gallery", *local.SLUGS, "recheck")


def plain_number(value):
    return type(value) in (float,int) and math.isfinite(value)


def probe(folder, phase, *args, after_ms=0):
    launch = read(folder / "launch.json")
    need(set(launch) == {"argv","pid","elapsed_ms","start_qpc_ms","end_qpc_ms","returncode","timed_out",
                         "presentmon","presentmon_error","stdout_sha256","stderr_sha256"}
         and PureWindowsPath(launch["argv"][0]).name == local.PROBE and launch["argv"][1:] == list(args)
         and all(launch[k] is None for k in ("presentmon","presentmon_error"))
         and exact(launch["returncode"], 0) and launch["timed_out"] is False
         and type(launch["pid"]) is int and 0 < launch["pid"] < 2**32
         and all(plain_number(launch[k]) and launch[k] >= 0
                 for k in ("elapsed_ms","start_qpc_ms","end_qpc_ms"))
         # The end sample follows the elapsed sample. Permit only independent
         # float rounding in the duration comparison, never a longer timeout.
         and 0 < launch["elapsed_ms"] <= 30000
         and max(0,launch["elapsed_ms"]-.001) <= launch["end_qpc_ms"]-launch["start_qpc_ms"] <= 30000
         and all(launch[k+"_sha256"] == sha(folder / (k+".bin")) for k in ("stdout","stderr")),
         "unverified probe invocation")
    need(max(after_ms, phase["start_qpc_ms"]) <= launch["start_qpc_ms"]
         < launch["end_qpc_ms"] <= phase["stop_qpc_ms"], "probe outside its phase or out of sequence")
    return read(folder / "stdout.bin"), launch["end_qpc_ms"]


def transcript(path):
    return [shared.json_object(raw) for raw in path.read_bytes().splitlines()]


def frame(directory, snapshot, package, session, phase):
    arm = directory.name
    need(set(session) == {"command","package_sha256","events","captures","d3d12_debug_layer_requested",
                          "return_code","phase_starts","retired_at","stats_sha256"}, "unknown session members")
    command = session["command"]
    need(len(command) == 13 and PureWindowsPath(command[0]).name == device.READER and command[1] == "--package"
         and PureWindowsPath(command[2]).parts[-3:] == ("pair",arm,"scene.nwp")
         and command[3:9] == ["--session","--width","160","--height","90","--stats-json"]
         and PureWindowsPath(command[9]) == PureWindowsPath(command[11])/"stats.json"
         and PureWindowsPath(command[11]).name == arm and command[10] == "--capture-dir"
         and command[12] == "--observe-native-failure", "nonstandard hardware invocation")
    adapter = device.reader_identity(snapshot)
    local.selected_luid(directory/"stderr.log", snapshot)
    events = transcript(directory/"stdout.jsonl")
    commands = transcript(directory/"commands.jsonl")
    expected = [dict(event="ready",adapter_identity_queried=True,package_sha256=package,**adapter),
                dict(event="rendered",ok=True,tick=source.TICK,capture=True,stats=True,exit_code=0),
                dict(event="shutdown",ok=True,fence_retired=True,session_renders=1)]
    need(exact(events, expected) and exact(session["events"],expected)
         and exact(shared.json_record_array((directory/"events.json").read_bytes()),expected)
         and session["package_sha256"] == package and exact(session["return_code"],0)
         and session["d3d12_debug_layer_requested"] is False, "unverified hardware events or missing retirement")
    need([item["command"] for item in commands] == ["render 540000","quit"]
         and all(set(item)=={"command","at"} and plain_number(item["at"]) for item in commands),
         "not exactly one render and quit")
    times = session["phase_starts"]
    need(set(times)=={"load","render","retire"} and
         all(plain_number(t) for t in (*times.values(),session["retired_at"])) and
         phase["start"] <= times["load"] <= times["render"] <= commands[0]["at"] <= times["retire"]
         <= commands[1]["at"] <= session["retired_at"] <= min(phase["stop"],phase["start"]+100)
         and times["render"] - times["load"] <= 15 and times["retire"] - times["render"] <= 24
         and session["retired_at"] - times["retire"] <= 10,"session budget or journal order differs")
    stats = read(directory/"stats.json")
    required = dict(**adapter,adapter_identity_queried=True,package_sha256=package,fence_retired=True,
                    session_renders=1,frames_rendered=1,width=160,height=90,post_initialization_allocation_violation=False)
    need(exact({k:stats[k] for k in required},required) and sha(directory/"stats.json")==session["stats_sha256"],
         "native statistics differ")
    path = directory/f"tick_{source.TICK}.rgba32f"
    capture, = session["captures"]
    measured = local.native.scan_capture(path,extent=source.EXTENT,linear_rgb=True)
    measured["file"] = capture["file"]
    need(exact(capture,dict(tick=source.TICK,**measured)) and
         PureWindowsPath(capture["file"]) == PureWindowsPath(command[11])/path.name,"capture receipt differs")
    return pixels.compare_frame(path,arm)


def stage_files(root, dest, record, status, done):
    """Only the failure stage may have a subset of its ordinary raw members."""
    allowed, required = set(),set()
    def register(phase,name,members):
        if phase < len(record["phases"]):
            allowed.update(name+m for m in members)
            if phase < done:
                required.update(name+m for m in members)
    register(0,"inventory/",PROBE_MEMBERS)
    if status != "choice-required":
        for name in ("index/","luid/"):
            register(0,name,PROBE_MEMBERS)
        register(0,"",{"telemetry.json"})
        for arm in pixels.ARMS:
            register(1,arm+"/",SESSION_MEMBERS)
        for i,slug in enumerate(local.SLUGS,2):
            register(i,slug+"/",PROBE_MEMBERS)
        register(6,"final/",PROBE_MEMBERS)
    present = {row["path"] for row in record["files"]}
    need(required <= present <= allowed, "extra, missing or out-of-sequence observation")
    if status == "incomplete" and len(record["phases"]) == 2:
        if any(name.startswith("selected/") for name in present):
            need({f"stock/{m}" for m in SESSION_MEMBERS} <= present, "selected preceded completed stock")
            frame(dest/"stock", record["selection"]["snapshot"],sha(root/"pair/stock/scene.nwp"),
                  record["capture"]["sessions"][0],record["phases"][1])


def replay(root, doc, anchors, dest, deadline, prior=None):
    rec = read(dest/local.RECEIPT)
    status,phases = rec["status"],rec["phases"]
    need(set(rec)=={"schema","nonce","started","anchors","source","tree","run","attempt","choice","phases",
                   "status","failure","selection","identity","capture","gallery","films","files"}
         and rec["schema"]==local.OBSERVATION and exact(rec["anchors"],anchors)
         and all(rec[k]==doc[k] for k in ("source","tree","run","attempt"))
         and re.fullmatch("[0-9a-f]{32}",rec["nonce"])
         and datetime.datetime.fromisoformat(rec["started"]).utcoffset() == datetime.timedelta(0)
         and exact(rec["files"],local.files(dest,local.RECEIPT,deadline)), "unbound private observation")
    failed = status=="incomplete"
    need(status in ("choice-required","incomplete","complete") and 0 < len(phases) <= len(PHASES)
         and ((failed and set(rec["failure"])=={"phase","error"} and rec["failure"]["phase"]==phases[-1]["name"]
               and type(rec["failure"]["error"]) is str) or
              (not failed and rec["failure"] is None and len(phases)==(1 if status=="choice-required" else 7))),
         "wrong completion or first failure")
    limits = [240,120,*(math.ceil(d["presentation_end"]/48000)+60 for d in doc["demos"]),60]
    for i,phase in enumerate(phases):
        need(set(phase)=={"name","start","stop","start_qpc_ms","stop_qpc_ms"} and phase["name"]==PHASES[i]
             and all(plain_number(phase[k]) for k in ("start","stop","start_qpc_ms","stop_qpc_ms"))
             and (not i or (phases[i-1]["stop"] <= phase["start"]
                            and phases[i-1]["stop_qpc_ms"] <= phase["start_qpc_ms"]))
             and 0 <= phase["stop_qpc_ms"]-phase["start_qpc_ms"] <= limits[i]*1000
             and 0 <= phase["stop"]-phase["start"] <= limits[i],"invalid or expired phase")
    done = len(phases)-int(failed)
    stage_files(root,dest,rec,status,done)
    index, expected = rec["choice"]
    device.validate_choice(index,expected)
    need((prior is None and index is None) or (prior is not None and prior["status"]=="choice-required"
         and prior["nonce"]!=rec["nonce"] and prior["selection"]["choices"].get(index)==expected
         and index is not None), "indexed proof requires original, distinct pre-render inventory")
    summary = {"schema":"nodewerk.film-local-summary.v1","source":doc["source"],"tree":doc["tree"],
               "profile":"film-local","tier":"unclassified","outcome":status,"arms":0,"frames":0,
               "maximum_anchor_error":None,"films":{},"reason":PHASES[done] if failed else None}
    if not done or status=="choice-required":
        need(exact(rec["capture"],dict(sessions=[],frames_submitted=0,frames_captured=0))
             and rec["films"]=={} and rec["gallery"] is None and rec["identity"] is None,
             "preflight-only observation cannot claim rendering")
        if not done:
            return rec,summary
    calls = iter(("inventory","index","luid"))
    previous_end = 0
    def preflight(*args):
        nonlocal previous_end
        result,previous_end = probe(dest/next(calls),phases[0],*args,after_ms=previous_end)
        return result
    selected = device.select(preflight,index=index,expected=expected)
    need(exact(selected,rec["selection"]) and (selected["status"]=="choice-required") == (status=="choice-required"),
         "fresh probes do not substantiate selection")
    if status=="choice-required":
        return rec,summary
    identity = local.identify(selected,read(dest/"telemetry.json"))
    need(exact(identity,rec["identity"]), "independent telemetry or comparability differs")
    snapshot = selected["snapshot"]
    adapter = snapshot["adapter"]
    summary["tier"] = devices.physical_device_tier(adapter["vendor_id"],adapter["device_id"]) or "unclassified"
    if done>=2:
        capture = rec["capture"]
        need(exact(capture,dict(sessions=capture["sessions"],adapter=device.reader_identity(snapshot),
                   frames_submitted=2,frames_captured=2)),"inconsistent submission counts")
        measured = {arm:frame(dest/arm,snapshot,sha(root/"pair"/arm/"scene.nwp"),s,phases[1])
                    for arm,s in zip(pixels.ARMS,capture["sessions"],strict=True)}
        need(capture["sessions"][0]["retired_at"] <= capture["sessions"][1]["phase_starts"]["load"]
             and exact(rec["gallery"],measured),"nonserial sessions or wrong anchors")
        pixels.compare_pair(measured)
        error = max(abs(value-baseline) for arm in pixels.ARMS
                    for observed,reference in zip(measured[arm]["rgb"],pixels.RGB[arm],strict=True)
                    for value,baseline in zip(observed,reference,strict=True))
        summary.update(arms=2,frames=2,maximum_anchor_error=error)
    else:
        need(rec["gallery"] is None,"incomplete pair claimed")
    results = {}
    for i,(slug,row) in enumerate(zip(local.SLUGS,doc["demos"],strict=True),2):
        if i>=done:
            break
        launch = read(dest/slug/"launch.json")
        need(set(launch)=={"argv","first","start","stop","returncode","cleanup"} and
             len(launch["argv"])==1 and PureWindowsPath(launch["argv"][0]).parts[-4:]==
             ("production",slug,"FHD",local.PLAYER) and exact(launch["returncode"],0)
             and launch["cleanup"] is None and all(plain_number(launch[k]) for k in ("first","start","stop"))
             and launch["start"]==phases[i]["start"]
             and launch["start"] <= launch["first"] <= launch["stop"] <= phases[i]["stop"]
             and launch["first"]-launch["start"]<=30,"wrong player launch or retirement")
        results[slug] = local.playback_record(dest/slug,row,snapshot)
        summary["films"][slug] = dict(completed=True,cues=len(row["clips"]),discontinuities=0,underruns=0)
    need(exact(rec["films"],results),"unverified playback claims")
    if done==7:
        final,_ = probe(dest/"final",phases[-1],"--adapter-luid",adapter["adapter_luid"])
        need(exact(snapshot,final),"hardware changed")
    return rec,summary


def receive(packet, result, *, archive, index, launcher, prior=None):
    """Pins come from the trusted candidate receipt, never from an operator log."""
    deadline = time.monotonic()+240
    with tempfile.TemporaryDirectory() as temp:
        scratch = Path(temp).resolve()
        root = scratch/"packet"
        need(sha(packet)==archive,"wrong service ZIP")
        local.extract(packet,root,deadline)
        need(sha(root/"run-local.ps1")==launcher,"wrong trusted launcher")
        doc = local.verify(root,index,deadline)
        previous = None
        for position,path in enumerate(([prior] if prior else [])+[result]):
            dest = scratch/str(position)
            local.extract(path,dest,deadline,private=True)
            previous,summary = replay(root,doc,dict(index=index,archive=archive),dest,deadline,previous)
        return summary


if __name__=="__main__":
    import json
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packet",type=Path)
    parser.add_argument("result",type=Path)
    parser.add_argument("--prior",type=Path)
    for pin in ("archive","index","launcher"):
        parser.add_argument("--"+pin,required=True)
    print(json.dumps(receive(**vars(parser.parse_args())),sort_keys=True))
