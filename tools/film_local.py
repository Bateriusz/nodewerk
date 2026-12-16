"""One private offline observation of the exact four Production films and gallery pair."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import importlib
import json
import math
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import subprocess
import sys
import time
import uuid
import zipfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE / "ci")]
import audio_song
import bunt_raster_native as native
import film_local_device as device
from film_local_device import need
import hardware_evidence_devices as devices
import nw13_physical_film as shared
import nw45_point_shadow_pixels as pixels
import nw45_point_shadow_source as source
import nwp_package as nwp
import validation_gpu_telemetry as gpu

SCHEMA = "nodewerk.film-local.v1"
OBSERVATION = "nodewerk.film-local-observation.v1"
INDEX = "film-local.json"
RECEIPT = "observation.json"
PROBE = "nw11_capability_probe.exe"
PLAYER = "nodewerk-player.exe"
SLUGS = ("nw45-stairwell", "candytron", "debris-village-study", "theta")
HELPERS = shared.HELPERS + ("film_local_device.py", "film_local.py", "ci/bunt_raster_native.py",
                            "ci/native_wait_observation.py", "ci/nw45_point_shadow_source.py",
                            "ci/nw45_point_shadow_pixels.py", "launch-template.ps1.in")
PAIR = {"extent": list(source.EXTENT), "tick": source.TICK, "arms": list(pixels.ARMS)}
APPLICATIONS = (device.READER,)
sha, save = shared.sha, shared.write_json


def exact(a, b):
    return json.dumps(a, sort_keys=True, allow_nan=False) == json.dumps(b, sort_keys=True, allow_nan=False)


def read(path):
    return shared.json_object(path.read_bytes())


def remaining(deadline, cap=math.inf):
    left = min(cap, deadline - time.monotonic())
    if left <= 0:
        raise TimeoutError("phase expired")
    return left


def files(root, omit, deadline):
    need(not (root / shared.INDEX).exists(), "unexpected legacy index")
    result, known = [], set()
    for path in sorted(root.rglob("*"), key=lambda p:p.as_posix()):
        remaining(deadline)
        name = shared.relative_name(path.relative_to(root).as_posix())
        need(not path.is_symlink() and not getattr(path, "is_junction", lambda:False)()
             and name.casefold() not in known, "linked or duplicate member")
        known.add(name.casefold())
        if path.is_dir() or name == omit:
            continue
        result.append(dict(path=name, bytes=path.stat().st_size, sha256=sha(shared.member(root, name))))
    remaining(deadline)
    return result


def extract(archive, target, deadline, *, private=False):
    """The authenticated service zip and the untrusted return have independent ceilings."""
    compressed, expanded, count = (64, 128, 256) if private else (512, 1024, 16384)
    need(archive.stat().st_size <= compressed << 20, "oversize ZIP")
    with zipfile.ZipFile(archive) as z:
        infos = z.infolist()
        need(0 < len(infos) <= count and sum(i.file_size for i in infos) <= expanded << 20,
             "expanded archive limit")
        entries, aliases = set(), {}
        for i in infos:
            remaining(deadline)
            name = shared.relative_name(i.filename)
            need(i.orig_filename == name and name not in entries and not i.flag_bits & 1
                 and not i.external_attr & 0x410 and stat.S_IFMT(i.external_attr >> 16) in (0, stat.S_IFREG),
                 "linked, encrypted or duplicate member")
            entries.add(name)
            for part in (Path(name), *Path(name).parents):
                key = part.as_posix()
                need(aliases.setdefault(key.casefold(), key) == key and
                     (part == Path(name) or key not in entries), "ambiguous archive path")
        need(not any(p.as_posix() in entries for name in entries for p in Path(name).parents),
             "file/directory collision")
        target.mkdir()
        for i in infos:
            dest = target / i.filename
            dest.parent.mkdir(parents=True, exist_ok=True)
            with z.open(i) as src, dest.open("xb") as out:
                while data := src.read(1 << 20):
                    remaining(deadline)
                    out.write(data)
            need(dest.stat().st_size == i.file_size, "short archive member")


def demo(directory, slug, graph_blob):
    row = read(directory / "FHD/composition.json")
    package = directory / "FHD/film.nwp"
    model = nwp.decode_package(package.read_bytes())
    score = audio_song.decode_song(model.audio_song)
    need(row["target"] == slug and row["render_extent"] == [1920,1080] and row["native_assets_verified"] is True
         and sha(directory / "FHD" / PLAYER) == row["executable_sha256"]
         and sha(package) == row["package_sha256"] and shared.digest(model.audio_song) == row["score_sha256"]
         and score["duration_ticks"] == row["score_end"] <= row["presentation_end"]
         and len(row["clips"]) == row["clip_count"] > 0, "film, score or endpoint mismatch")
    return {"target": "sample." + slug, "source_blob": graph_blob, "receipt": sha(directory / "receipt.json"),
            "composition": sha(directory / "FHD/composition.json"), "audio_version": score["version"],
            **{k: row[k] for k in ("render_extent","executable_sha256","package_sha256","score_sha256",
                                   "clips","title_count","score_end","presentation_end")}}


CANDIDATE_CLOSURE = "film-local-rgt1-startup.v1"
CANDIDATE_HELPER = "nw06_retained_procedural_tables.py"
CANDIDATE_PTH = "python/python312._pth"
CANDIDATE_PTH_BYTES = b"Lib\r\nDLLs\r\n"
CANDIDATE_HELPER_MAX = 64 << 10
CANDIDATE_FACTS_MAX = 1 << 20


def _bounded_packet_member(root, name, cap, deadline):
    remaining(deadline)
    p = shared.member(root,name)
    need(p.lstat().st_nlink == 1, "linked candidate packet member")
    with p.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        need(stat.S_ISREG(opened.st_mode) and opened.st_nlink == 1 and 0 < opened.st_size <= cap,
             "candidate packet member outside byte bound")
        data = stream.read(cap+1)
    need(len(data) == opened.st_size, "changed candidate packet member")
    remaining(deadline)
    return data


def candidate_startup_manifest(root, deadline, *, staged=False):
    """Fixed Python startup declaration; no execution or package decode."""
    p = root/"python"
    items = files(p, INDEX, deadline)
    by_path = {row["path"]:row for row in items}
    need(len(by_path)==len(items) and len({name.casefold() for name in by_path})==len(items),
         "aliased candidate Python runtime paths")
    need(set(("python.exe","python312.dll","Lib/os.py","Lib/encodings/__init__.py","Lib/json/__init__.py"))
         <= by_path.keys() and any(name.startswith("DLLs/") for name in by_path),
         "missing approved CPython 3.12 startup roots")
    actual=set()
    for name in by_path:
        parts=tuple(part.casefold() for part in name.split("/"))
        leaf=parts[-1]
        if leaf.endswith("._pth"):
            actual.add("python/"+name)
        else:
            need(not ({"site-packages","sitecustomize","usercustomize"} & set(parts))
                 and leaf != "pyvenv.cfg" and not leaf.startswith(("sitecustomize.","usercustomize."))
                 and not leaf.endswith((".pth",".pyc",".pyo",".zip")),
                 "unapproved candidate Python startup file")
    need(not (root/"pyvenv.cfg").exists() and actual == (set() if staged else {CANDIDATE_PTH}),
         "unexpected candidate Python path override")
    overrides=None if staged else _bounded_packet_member(root,CANDIDATE_PTH,len(CANDIDATE_PTH_BYTES),deadline)
    need(staged or overrides == CANDIDATE_PTH_BYTES, "unapproved candidate Python paths/site")
    return {"role":CANDIDATE_CLOSURE,"paths":["Lib","DLLs"],
            "startup":{name:by_path[name]["sha256"] for name in ("python.exe","python312.dll",
                     "Lib/os.py","Lib/encodings/__init__.py","Lib/json/__init__.py")},
            "runtime_sha256":shared.digest(json.dumps(items,sort_keys=True,separators=(",",":"),allow_nan=False).encode()),
            "policy_sha256":None if staged else shared.digest(overrides)}


def _candidate_search_path(root, entries):
    error="candidate interpreter started outside its exact bundled roots"
    paths=[str((root/p).resolve(strict=True)).casefold() for p in ("tools","tools/ci","python/Lib","python/DLLs")]
    seen=[]
    for entry in entries:
        need(type(entry) is str and Path(entry).is_absolute(),error)
        path=Path(entry)
        # The existing NW-13 and NW-11 PE helpers both prepend bundled tools.
        # A foreign path or alias never disappears in the stable normalization.
        name=str(path).casefold()
        need(name in paths and path.is_dir() and str(path.resolve(strict=True)).casefold()==name,error)
        seen.append(name)
    need(seen in (paths,[paths[0],*paths],[paths[0],paths[0],*paths]),error)
    return tuple(dict.fromkeys(seen))


def verify_candidate_environment(root):
    flags=sys.flags
    need(flags.isolated == flags.ignore_environment == flags.no_user_site == flags.no_site == 1
         and flags.dont_write_bytecode == 1 and sys.version_info[:2]==(3,12)
         and "site" not in sys.modules
         and Path(sys.executable).resolve()==(root/"python/python.exe").resolve(),
         "candidate interpreter started outside its exact bundled roots")
    _candidate_search_path(root,sys.path)
    import importlib.util
    key=CANDIDATE_HELPER.removesuffix(".py")
    spec=importlib.util.find_spec(key)
    expected=(root/"tools"/CANDIDATE_HELPER).resolve()
    need(spec is not None and type(spec.origin) is str and Path(spec.origin).resolve()==expected,
         "candidate decoder resolves outside its packet")
    return key,expected


def candidate_packet_signal(doc):
    # This can only require stricter closure. It never authenticates delivery
    # or selects source epochs; the independent owner has its own live pins.
    bound=doc.get("production")
    return ((type(bound) is dict and bound.get("pr")=="299" and
             bound.get("source_ref")=="refs/heads/dot/nw295-rdl12-typed-geometry-tables") or
            any(row["path"].casefold() in {CANDIDATE_PTH.casefold(),("tools/"+CANDIDATE_HELPER).casefold()}
                for row in doc["files"]))


def candidate_packet_facts(root, doc, facts, deadline, *, expected=None):
    """Packet closure, not authenticated Git or workflow authority."""
    role=facts.get("candidate_startup")
    paths={item["path"] for item in doc["files"]}
    reserved={CANDIDATE_PTH, "tools/"+CANDIDATE_HELPER}
    if "candidate_startup" not in facts and not candidate_packet_signal(doc) and expected is not True:
        return False
    need(expected is not False and type(role) is dict and set(role)=={"runtime","helpers","decoder"}
         and reserved <= paths and type(role["helpers"]) is dict
         and set(role["helpers"])=={"count","sha256"} and type(role["helpers"]["count"]) is int
         and role["helpers"]["count"]==len(set(HELPERS))+2
         and shared.HEX64.fullmatch(role["helpers"]["sha256"]), "missing candidate runtime/helper closure")
    payload=_bounded_packet_member(root,"tools/"+CANDIDATE_HELPER,CANDIDATE_HELPER_MAX,deadline)
    decoder=role["decoder"]
    need(type(decoder) is dict and set(decoder)=={"path","bytes","sha256","blob"}
         and decoder["path"]=="tools/"+CANDIDATE_HELPER and decoder["bytes"]==len(payload)
         and decoder["sha256"]==shared.digest(payload) and shared.HEX40.fullmatch(decoder["blob"])
         and exact(role["runtime"],candidate_startup_manifest(root,deadline)),
         "wrong candidate runtime/helper identity")
    return True


def verify(root, index, deadline, *, expected_candidate=None, bundled=False):
    need(shared.HEX64.fullmatch(index) and sha(root / INDEX) == index, "wrong local index")
    doc = read(root / INDEX)
    need(set(doc) == {"schema","role","repository","source","tree","plan_id","workflow","run","attempt",
                      "production","pair","demos","build","files"} and doc["schema"] == SCHEMA
         and doc["role"] == "offline-handoff" and doc["repository"] == "Bateriusz/nodewerk"
         and all(shared.HEX40.fullmatch(doc[k]) for k in ("source","tree"))
         and all(re.fullmatch("[1-9][0-9]{0,19}",doc[k]) for k in ("run","attempt"))
         and exact(doc["pair"], PAIR) and exact(doc["files"], files(root, INDEX, deadline)),
         "wrong identity or incomplete files")
    need(sha(root / "provenance/build.json") == doc["build"], "wrong build provenance")
    facts = (read(root / "provenance/build.json") if expected_candidate is None and not candidate_packet_signal(doc) else
             shared.json_object(_bounded_packet_member(root,"provenance/build.json",CANDIDATE_FACTS_MAX,deadline)))
    candidate=candidate_packet_facts(root,doc,facts,deadline,expected=expected_candidate)
    runtime=verify_candidate_environment(root) if candidate and bundled else None
    need(exact(facts.get("calibration"), source.calibration_identity()), "wrong historical calibration identity")
    source.require_calibration_objects(facts.get("objects"))
    calibration = shared.member(root, "pair/end-gallery.nwgraph")
    need(calibration.lstat().st_nlink == 1, "linked historical gallery calibration")
    with calibration.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        need(stat.S_ISREG(opened.st_mode) and opened.st_nlink == 1, "linked historical gallery calibration")
        source.calibration_bytes(stream.read(source.CALIBRATION_BYTES + 1))
    for arm in pixels.ARMS:
        nwp.decode_package((root / "pair" / arm / "scene.nwp").read_bytes())
    for slug, row in zip(SLUGS, doc["demos"], strict=True):
        remaining(deadline)
        need(exact(row, demo(root / "production" / slug, slug, row["source_blob"])), "wrong film")
    if runtime is not None:
        name,expected=runtime
        loaded=sys.modules.get(name)
        need(loaded is not None and Path(loaded.__file__).resolve()==expected,
             "bundled candidate never decoded its typed film")
    return doc


def smoke(root, doc, deadline):
    for name in shared.HELPERS:
        importlib.import_module(Path(name).stem)

    def invoke(path, args, expected):
        p = subprocess.run([path, *args], cwd=path.parent, capture_output=True, timeout=remaining(deadline, 20))
        need(p.returncode == expected, "non-device test failed for " + path.name)
        return p.stdout
    need(exact(shared.json_object(invoke(root / "bin" / PROBE, ["--self-check"], 0)),
               dict(format="nw11-capability-snapshot",version=1,status="self_check_ok")), "wrong probe")
    invoke(root / "bin" / device.READER, [], 2)
    for slug, row in zip(SLUGS, doc["demos"], strict=True):
        output = invoke(root / "production" / slug / "FHD" / PLAYER, ["--verify-assets"], 0)
        expected = [f"NW_FILM_ASSETS=verified cues:{len(row['clips'])} titles:{row['title_count']} "
                    f"score_end:{row['score_end']} presentation_end:{row['presentation_end']}",
                    f"NW_FILM_PACKAGE_SHA256={row['package_sha256']} NW_FILM_SCORE_SHA256={row['score_sha256']}"]
        need(output.decode().splitlines() == expected, "wrong player asset receipt")
    need(exact(files(root, INDEX, deadline), doc["files"]), "packet changed in smoke")


def selected_luid(path, snapshot):
    prefix = b"NODEWERK_SELECTED_ADAPTER_LUID="
    need([line for line in path.read_bytes().splitlines() if line.startswith(prefix)] ==
         [prefix + snapshot["adapter"]["adapter_luid"].encode("ascii")], "native selected adapter drift")


def playback_record(output, row, snapshot):
    selected_luid(output / "stderr.bin", snapshot)
    lines = [line for line in (output / "stdout.bin").read_text(encoding="utf-8").splitlines()
             if line.startswith(("NW20_AUDIO_FORMAT=", "NW20_PRESENTED_CUE=", "NW20_PLAYBACK=", "NW20_LAST_CUE="))]
    clips = row["clips"]
    end = row["presentation_end"]
    extra = [{"label":"coda", "begin":row["score_end"], "end":end}] if end > row["score_end"] else []
    need(len(lines) == len(clips) + len(extra) + 3 and
         lines.pop(1) == f"NW20_AUDIO_FORMAT=NWAS{row['audio_version']} NW20_SCORE_SHA256={row['score_sha256']}",
         "missing audio or cue records")
    ticks = []
    for i, cue in enumerate(clips + extra):
        prefix = f'NW20_PRESENTED_CUE=cue:{i} name:"{cue["label"]}" tick:'
        line = lines[i]
        need(line.startswith(prefix) and re.fullmatch("[0-9]+", line[len(prefix):]), "missing or wrong cue")
        tick = int(line[len(prefix):])
        need(cue["begin"] <= tick < cue["end"] and (i or not tick), "cue outside its actual interval")
        ticks.append(tick)
    # Generic films do not compile The Cube's special closing-caption row.
    match = re.fullmatch(r"NW20_PLAYBACK=natural tick:([0-9]+) " +
                         f"visible_cues:{len(clips)} coda:{len(extra)} presentation_end_tick:{end} "
                         "closing_caption_presented:0", lines[-2])
    need(match and int(match[1]) >= end and lines[-1] ==
         f"NW20_LAST_CUE={len(clips)-1} AUDIO_UNDERRUNS=0 AUDIO_CLOCK_DISCONTINUITIES=0",
         "playback incomplete or discontinuous")
    return {"ticks":ticks, "end":int(match[1])}


def play(path, dest, snapshot, row, started, end):
    dest.mkdir()
    out, err = dest / "stdout.bin", dest / "stderr.bin"
    env = {**os.environ, "NODEWERK_ADAPTER_LUID":snapshot["adapter"]["adapter_luid"]}
    launch = dict(argv=[str(path)], first=None, start=started, returncode=None, cleanup=None)
    try:
        with out.open("xb") as stdout, err.open("xb") as stderr:
            proc = subprocess.Popen([path], cwd=path.parent, env=env, stdout=stdout, stderr=stderr)
            try:
                while True:
                    if launch["first"] is None:
                        if b"NW20_PRESENTED_CUE=cue:0 " in out.read_bytes():
                            launch["first"] = time.monotonic()
                        remaining(started + 30)
                    remaining(end - 20)
                    if proc.poll() is not None:
                        break
                    time.sleep(min(.05, remaining(end - 20)))
            finally:
                if proc.poll() is None:
                    try:
                        proc.kill()
                        proc.wait(timeout=remaining(end))
                    except (OSError, subprocess.TimeoutExpired, TimeoutError) as error:
                        launch["cleanup"] = str(error)
                launch["returncode"] = proc.returncode
    finally:
        launch["stop"] = time.monotonic()
        save(dest / "launch.json", launch)
    need(launch["returncode"] == 0 and launch["first"] is not None, "film exited without complete playback")
    return playback_record(dest, row, snapshot)


def run_pair(root, dest, snapshot, record, deadline):
    measured = {}
    for arm in pixels.ARMS:
        print("START gallery " + arm, flush=True)
        native.capture_session(root / "bin" / device.READER, root / "pair" / arm / "scene.nwp",
                               [source.TICK], dest / arm, record, deadline, extent=source.EXTENT,
                               frame_budget=2, observe_native_failure=True, linear_rgb=True, record_stdout=True,
                               physical_snapshot=snapshot,
                               on_frame=lambda tick, path: measured.update({arm:pixels.compare_frame(path, arm)}))
        selected_luid(dest / arm / "stderr.log", snapshot)
        remaining(deadline)
        print("END gallery " + arm, flush=True)
    pixels.compare_pair(measured)
    return measured


def identify(selection, observations):
    snapshot = selection["snapshot"]
    return gpu.physical_identity(observations, snapshot["adapter"], driver=snapshot["driver_version"],
                                 applications=APPLICATIONS)


def probe_call(root, output, deadline, *args):
    print("START probe", args[0], flush=True)
    path = root / "bin" / PROBE
    launch = shared.capture_process([path, *args], output, cwd=path.parent, timeout=remaining(deadline, 30))
    need(launch["returncode"] == 0 and launch["timed_out"] is False, "probe failed")
    remaining(deadline)
    print("END probe", args[0], flush=True)
    return read(output / "stdout.bin")


def continuation(root, doc, anchors, choices):
    # Never repin executable instructions from mutable local bytes.
    trusted = {item["path"]:item["sha256"] for item in doc["files"]}
    name = "tools/launch-template.ps1.in"
    raw = shared.member(root,name).read_bytes()
    need(shared.digest(raw) == trusted[name] and sha(shared.member(root,"run-local.ps1")) == trusted["run-local.ps1"],
         "launcher or template changed during selection")
    template = raw.decode("ascii").strip()
    for key, value in {"source":doc["source"], "run":doc["run"], "attempt":doc["attempt"],
                       "archive_sha256":anchors["archive"], "index_sha256":anchors["index"],
                       "launcher_sha256":trusted["run-local.ps1"]}.items():
        need(re.fullmatch("[0-9a-f]+",value), "unsafe continuation value")
        template = template.replace("<" + key + ">", value)
    for index, expected in choices.items():
        device.validate_choice(index,expected)
        print("Candidate", index, expected)
        print(f"{template} -AdapterIndex '{index}' -ExpectedAdapter '{expected}'", flush=True)


def seal(dest, record, deadline):
    record["files"] = files(dest, RECEIPT, deadline)
    save(dest / RECEIPT, record)
    target = dest.with_suffix(".zip")
    need(len(record["files"]) < 256 and sum(r["bytes"] for r in record["files"]) +
         (dest / RECEIPT).stat().st_size <= 128 << 20, "return exceeds private ceiling")
    with zipfile.ZipFile(target, "x", compression=zipfile.ZIP_DEFLATED) as z:
        for name in [r["path"] for r in record["files"]] + [RECEIPT]:
            remaining(deadline)
            z.write(dest / name, name)
    remaining(deadline)
    need(target.stat().st_size <= 64 << 20, "compressed return exceeds private ceiling")
    print("Keep this ZIP private and return it only in the conversation:", target, flush=True)


def collect(root, doc, anchors, choice):
    nonce = uuid.uuid4().hex
    dest = root.parent / f"private-result-{doc['run']}-{doc['attempt']}-{nonce}"
    dest.mkdir()
    record = dict(schema=OBSERVATION, nonce=nonce, started=datetime.now(timezone.utc).isoformat(),
                  anchors=anchors, source=doc["source"], tree=doc["tree"], run=doc["run"], attempt=doc["attempt"],
                  choice=choice, phases=[], status="incomplete", failure=None, selection=None, identity=None,
                  capture=dict(sessions=[], frames_submitted=0, frames_captured=0), gallery=None, films={})
    phases = record["phases"]

    def start(name, seconds):
        print("START", name, flush=True)
        now = time.monotonic()
        # Use the probe helper's high-resolution clock for launch containment.
        # Windows Python 3.12 need not share an epoch with time.monotonic().
        phases.append(dict(name=name,start=now,stop=None,start_qpc_ms=time.perf_counter()*1000,stop_qpc_ms=None))
        return now + seconds

    def finish(end):
        remaining(end)
        phases[-1]["stop_qpc_ms"] = time.perf_counter()*1000
        phases[-1]["stop"] = time.monotonic()
        print("END", phases[-1]["name"], flush=True)

    try:
        end = start("preflight", 240)
        step = iter(("inventory", "index", "luid"))
        selection = device.select(lambda *args:probe_call(root, dest / next(step), end - 20, *args),
                                  index=choice[0], expected=choice[1])
        record["selection"] = selection
        if selection["status"] == "choice-required":
            finish(end)
            record["status"] = "choice-required"
        else:
            observed = gpu.observe_physical_identity(root / "bin", applications=APPLICATIONS,
                        # Keep five seconds for evaluating committed required evidence even
                        # when every probe consumes 30 s and optional queries time out.
                        deadline=min(end - 25,time.monotonic()+130),
                        checkpoint=lambda partial: save(dest / "telemetry.json",partial))
            record["identity"] = identify(selection, observed)
            snapshot = selection["snapshot"]
            finish(end - 20)
            end = start("gallery", 120)
            record["gallery"] = run_pair(root,dest,snapshot,record["capture"],end-20)
            finish(end)
            print("Debris uses an intentionally silent clock. Candytron and Theta use marker scores.",flush=True)
            for slug, row in zip(SLUGS, doc["demos"], strict=True):
                end = start(slug, math.ceil(row["presentation_end"]/48000)+60)
                record["films"][slug] = play(root/"production"/slug/"FHD"/PLAYER,dest/slug,snapshot,row,
                                              phases[-1]["start"],end)
                finish(end)
            end = start("recheck",60)
            final = probe_call(root,dest/"final",end,"--adapter-luid",snapshot["adapter"]["adapter_luid"])
            need(exact(snapshot,final),"changed final device identity")
            verify(root,anchors["index"],end)
            finish(end)
            record["status"] = "complete"
    except Exception as error:
        phases[-1]["stop_qpc_ms"] = time.perf_counter()*1000
        phases[-1]["stop"] = time.monotonic()
        record["failure"] = {"phase":phases[-1]["name"], "error":repr(error)}
        print("FAIL",phases[-1]["name"],error,flush=True)
    seal(dest,record,time.monotonic()+30)
    if record["status"] == "choice-required":
        try:
            continuation(root,doc,anchors,selection["choices"])
        except (ValueError, KeyError, OSError):
            print("FAIL authenticated selection instructions changed. Retain the original download.",flush=True)
            return 1
        return 3
    return 0 if record["status"] == "complete" else 1


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("index")
    parser.add_argument("archive")
    parser.add_argument("remaining_ms",type=int)
    parser.add_argument("--choice",nargs=2,action="append")
    parser.add_argument("--verify-only",action="store_true")
    args = parser.parse_args()
    need(not args.choice or (len(args.choice) == 1 and not args.verify_only), "choice forbidden")
    choice = args.choice[0] if args.choice else [None,None]
    device.validate_choice(*choice)
    need(0 < args.remaining_ms <= 120000 and shared.HEX64.fullmatch(args.archive), "invalid external pins")
    deadline = time.monotonic() + args.remaining_ms / 1000
    root = HERE.parent
    doc = verify(root,args.index,deadline,bundled=True)
    if args.verify_only:
        smoke(root,doc,deadline)
        return 0
    return collect(root,doc,dict(index=args.index,archive=args.archive),choice)


if __name__ == "__main__":
    sys.exit(main())
