"""Disposable ordinary source, edit and composition controls for RDL7.

Every emitted input is an ordinary editable graph. There is no package patch,
render override, original-project carrier, or reduced full-source replacement.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import shutil
import struct
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci"), str(Path(__file__).parent)]
import film_screen_layers as screen
import nw03_compiler as compiler
import nw06_retained as retained
import nw13_audio as audio
import nw20_composition as composition
import nw20_whole_film as whole
import nwp_package as nwp
import nwp_retained
import ordered_surfaces_source_controls as controls
import release_sample_delivery as delivery

EXTENTS = {"1080p": (1920,1080), "1440p": (2560,1440), "2160p": (3840,2160)}
MASTER_START, MASTER_END, SCORE_END = 1001740, 1335653, 6010435
SCORE = "dc6d09cac99ea6036560b0eef42fe58217ee93662b0045d9a93de3eaf57d2620"
FIXED = (0, 38260, 250434, 292174, 302608, 333912)
# The old pulse seam and the new subtract begin are checked on both sides.
JOINS = (125216, 125217, 292173, 292174, 333912)
EDIT_TICK = 250434
REENTRY = (0, 1000, 2000, 0)
DIRECT_TICKS = tuple(dict.fromkeys((*FIXED, *JOINS)))
LINKED_TICKS = tuple(MASTER_START+t for t in DIRECT_TICKS)
SUBTRACT_TICKS = (292173, 292174, 302608, 333912)
KERNELS = {605, 606}


def need(condition, reason):
    if not condition:
        raise ValueError("ordered source links: " + reason)


def save_graph(document, path):
    path.write_text(compiler.emit_semantic_graph_text(document), encoding="utf-8", newline="\n")
    return sha256(path.read_bytes()).hexdigest()


def silent_sequence(folder, clips):
    """Standard clip/score graph; identical A occurrences share one bank."""
    duration = sum(row[1] for row in clips)
    score = {"format": audio.FORMAT, "version": 2, "tick_rate_hz": 48000, "duration_ticks": duration,
        "instruments": [{"id": "clock", "gain": 0}], "tracks": [{"id": "marker", "bus": "music", "notes": [
        {"instrument": "clock", "tick": 0, "duration": 24, "frequency_millihz": 330000, "velocity": 0}]}]}
    (folder / "clock.song.json").write_text(json.dumps(score, sort_keys=True)+"\n", encoding="utf-8", newline="\n")
    lines = ["nwgraph 1", f"profile {nwp.COMMON_PROFILE_ID} {nwp.COMMON_REQUIREMENTS_DIGEST}",
        "node clock nw.film.clock@1.0.0 frequency=initialization residency=logical",
        "node start nw.film.clip_begin@1.0.0 frequency=initialization residency=logical"]
    previous = "start"
    for i, (filename, span, local) in enumerate(clips):
        name = f"clip_{i}"
        lines += [f"node {name} nw.film.clip@1.0.0 frequency=initialization residency=logical",
            f"  param production {filename}", f"  param duration {span}", f"  param local_start {local}",
            f"  param label {name}", f"  input previous {previous}.out"]
        previous = name
    lines += ["node titles nw.film.title_begin@1.0.0 frequency=initialization residency=logical",
        "node score nw.film.score@1.0.0 frequency=initialization residency=logical", "  param source clock.song.json",
        f"  param sha256 {sha256(audio.compile_to_nwas(score)).hexdigest()}",
        "node compose nw.film.compose@1.0.0 frequency=initialization residency=logical",
        "  input clock clock.out", f"  input clips {previous}.out", "  input titles titles.out", "  input score score.out"]
    path = folder / "sequence.nwgraph"
    path.write_text("\n".join(lines)+"\n", encoding="utf-8", newline="\n")
    return path


def stage_master(base, master):
    """Copy the diagnostic source kit; repository attributes are not inputs."""
    import subprocess
    master.mkdir()
    tracked = subprocess.run(["git", "-C", str(ROOT), "ls-files", "--", "samples/theta"],
        capture_output=True, text=True, timeout=20, check=True).stdout.splitlines()
    members, omitted = {}, []
    for name in tracked:
        path = ROOT / name
        relative = path.relative_to(ROOT / "samples/theta").as_posix()
        raw = path.read_bytes()
        record = dict(path=relative, bytes=len(raw), sha256=sha256(raw).hexdigest())
        if relative == ".gitattributes":
            omitted.append(dict(record, reason="repository-only attributes; diagnostic child is adapted"))
            continue
        need(not any(part.startswith('.') for part in Path(relative).parts),
             "unexpected repository metadata in diagnostic source kit")
        destination = master / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(raw)
        members[relative] = record
    need(len(omitted) == 1 and "counterorbit.nwgraph" in members,
         "ordinary tracked source closure or explicit metadata omission changed")
    source = base / "counterorbit.nwgraph"
    replacement = source.read_bytes()
    (master / "counterorbit.nwgraph").write_bytes(replacement)
    manifest = dict(version=1, source_root="samples/theta", omitted=omitted,
        original_members=[members[name] for name in sorted(members)],
        replacement=dict(path="counterorbit.nwgraph", bytes=len(replacement),
                         sha256=sha256(replacement).hexdigest()))
    (master.parent / "source-kit.json").write_text(json.dumps(manifest, sort_keys=True, indent=2)+"\n",
                                                encoding="utf-8", newline="\n")
    check_master(master, manifest)
    return manifest


def check_master(master, manifest):
    """An exact diagnostic inventory, independent of the shared upload guard."""
    need(type(manifest) is dict and set(manifest) ==
         {"version", "source_root", "omitted", "original_members", "replacement"}
         and manifest["version"] == 1 and manifest["source_root"] == "samples/theta",
         "foreign source-kit manifest")
    omitted = manifest["omitted"]
    need(type(omitted) is list and len(omitted) == 1 and omitted[0]["path"] == ".gitattributes"
         and omitted[0]["reason"] == "repository-only attributes; diagnostic child is adapted",
         "diagnostic metadata omission differs")
    expected = {row["path"]: row for row in manifest["original_members"]}
    need(len(expected) == len(manifest["original_members"]) and
         manifest["replacement"]["path"] == "counterorbit.nwgraph" in expected,
         "missing or duplicate original source members")
    expected["counterorbit.nwgraph"] = manifest["replacement"]
    actual = {path.relative_to(master).as_posix(): path for path in master.rglob('*') if path.is_file()}
    need(actual.keys() == expected.keys(), "missing or foreign diagnostic source member")
    for name, row in expected.items():
        path = actual[name]
        need(not path.is_symlink() and set(row) == {"path", "bytes", "sha256"}
             and path.stat().st_size == row["bytes"] and sha256(path.read_bytes()).hexdigest() == row["sha256"],
             "diagnostic source bytes differ: " + name)


def stage(original, folder):
    folder.mkdir()
    base = folder / "base"
    controls.stage_sources(original, base)
    document = compiler.load_graph(base / "counterorbit.nwgraph")
    edits = folder / "edits"; edits.mkdir()
    edit_hashes = {}
    for name, node, key, change, _ in controls.edit_cases():
        print("START full-source edit " + name, flush=True)
        changed = deepcopy(document)
        value = json.loads(changed.nodes[node].params[key][0])
        change(value)
        controls.put_json(changed, node, key, value)
        retained.read(changed)
        edit_hashes[name] = save_graph(changed, edits / (name+".nwgraph"))
        print("DONE full-source edit " + name, flush=True)
    disabled = deepcopy(document)
    del disabled.nodes["render"].params["screen_layers"]
    save_graph(disabled, base / "subtract-disabled.nwgraph")
    muted = deepcopy(document)
    recipe = json.loads(muted.nodes["sparkles0"].params["recipe"][0])
    for branch in recipe["branches"]:
        branch["base_rgba8"][:3] = [0,0,0]
        for rectangle in branch["rectangles"]:
            rectangle["rgba8"][:3] = [0,0,0]
    controls.put_json(muted, "sparkles0", "recipe", recipe)
    save_graph(muted, base / "background-disabled.nwgraph")
    donor = deepcopy(document)
    layers = json.loads(donor.nodes["render"].params["screen_layers"][0])
    layer, = layers["layers"]
    need(layer["offset_track"]["keys"][-1]["value_q16"] == [65280]*3, "source subtract endpoint differs")
    layer["offset_track"]["keys"][-1]["value_q16"] = [65536]*3
    controls.put_json(donor, "render", "screen_layers", layers)
    save_graph(donor, base / "wrong-endpoint.nwgraph")
    for profile, extent in EXTENTS.items():
        if profile == "1080p": continue
        changed = deepcopy(document)
        changed.settings.update(nw06_output_width=str(extent[0]), nw06_output_height=str(extent[1]))
        save_graph(changed, base / ("direct-"+profile+".nwgraph"))
    master = folder / "master"
    # Copy the ordinary tracked sample closure. The authored source overrides
    # only one child; source receipts explicitly compare every other byte.
    stage_master(base, master)
    reentry = folder / "reentry"; reentry.mkdir()
    shutil.copyfile(base / "counterorbit.nwgraph", reentry / "a.nwgraph")
    shutil.copyfile(edits / "uv.nwgraph", reentry / "b.nwgraph")
    silent_sequence(reentry, (("a.nwgraph",1000,EDIT_TICK), ("b.nwgraph",1000,EDIT_TICK), ("a.nwgraph",1000,EDIT_TICK)))
    print("START source/master custody", flush=True)
    result = source_receipt(folder, edit_hashes)
    print("DONE source/master custody", flush=True)
    return result


def source_receipt(folder, edit_hashes=None):
    base = compiler.load_graph(folder / "base/counterorbit.nwgraph")
    need(sha256((folder / "base/counterorbit.nwgraph").read_bytes()).hexdigest() == controls.SOURCE_SHA,
         "foreign complete ordinary source")
    master = compiler.load_graph(folder / "master/theta.nwgraph")
    plan = composition.read(master)
    baseline = composition.read(compiler.load_graph(ROOT / "samples/theta/theta.nwgraph"))
    need(len(plan.clips) == 11 and len(plan.titles) == 2 and plan.score == baseline.score and
         sha256(plan.score).hexdigest() == SCORE and plan.end == plan.score_end == SCORE_END,
         "master title/score extent changed")
    need(plan.titles == baseline.titles, "master titles changed")
    flash, = [t for t in plan.titles if t.node == 'flash_cross_cut']
    rect, mask = composition.title_output_pixels(flash, EXTENTS['1080p'])
    need(flash.asset['id'] == 'uniform_screen_white' and rect == (0,0,1920,1080) and
         mask == b'\xff'*(1920*1080), 'title no longer has the independent unit-white reference')
    flash_codes = {str(MASTER_START+t):dict(zip(('code','quantization_tie_distance'),flash_code(flash,MASTER_START+t)))
                   for t in (0,38260)}
    for i, (old, new) in enumerate(zip(baseline.clips, plan.clips, strict=True)):
        need((replace(old, graph=new.graph, sources=new.sources) == new if i == 3 else old == new),
             "master peer or cue changed")
    cue = plan.clips[3]
    need((cue.target, cue.start, cue.end, cue.local_start) == ("counterorbit.nwgraph",MASTER_START,MASTER_END,0)
         and cue.graph == base.source_text, "full source does not own the original cue")
    for local in DIRECT_TICKS:
        global_tick = MASTER_START+local
        active = [p for p in plan.clips if p.start <= global_tick < p.end]
        titles = [p.node for p in plan.titles if p.start <= global_tick < p.end]
        need(active == [cue] and titles == (["flash_cross_cut"] if local in (0,38260) else []),
             "native point belongs to a different cue or title domain")
    settings = json.loads(base.nodes["render"].params["screen_layers"][0])
    old_graph = compiler.load_graph(ROOT / "samples/theta/counterorbit.nwgraph")
    old = json.loads(old_graph.nodes["film"].params["production"][0])["screen_layers"]
    need(settings == old, "existing authored subtract source changed")
    layer, = screen.parse(settings, retained.read(base).duration)
    subtract = {str(tick): layer.codes(tick)[0] for tick in SUBTRACT_TICKS}
    need(subtract == {"292173":0,"292174":0,"302608":63,"333912":254}, "subtract endpoints changed")
    reentry = composition.read(compiler.load_graph(folder / "reentry/sequence.nwgraph"))
    need([(c.start,c.end,c.local_start) for c in reentry.clips] == [(0,1000,EDIT_TICK),(1000,2000,EDIT_TICK),(2000,3000,EDIT_TICK)]
         and reentry.clips[0].graph == reentry.clips[2].graph != reentry.clips[1].graph and not reentry.titles,
         "ordinary A/B/A source does not bind two distinct siblings")
    if edit_hashes is None:
        edit_hashes = {name: sha256((folder / "edits" / (name+".nwgraph")).read_bytes()).hexdigest()
                       for name, *_ in controls.edit_cases()}
    return dict(graph_sha256=controls.SOURCE_SHA, master_sha256=sha256(master.source_text.encode()).hexdigest(),
        edits=edit_hashes, score_sha256=SCORE, end=SCORE_END, clips=11, titles=2,
        source_local_ticks=list(DIRECT_TICKS), master_ticks=list(LINKED_TICKS), subtract_codes=subtract, flash_codes=flash_codes,
        reentry_sha256=sha256((folder / "reentry/sequence.nwgraph").read_bytes()).hexdigest())


def linked_program(path, model, extent):
    document = compiler.load_graph(path)
    plan = composition.read(document)
    lowered = whole.lower_program(document, plan, whole.overlay_atlas(plan, extent), extent)
    roles = delivery.check_raster_program(document, plan, model, lowered=lowered)
    origins = delivery.raster_role_sources(plan, model)
    need(model.flags == 3 and model.capability.toolchain_dxc_version == "1.8.2407.7" and
         model.capability.toolchain_identity == "dxc:1.8.2407.7", "foreign linked release compiler")
    return plan, roles, origins


def flash_code(title, tick):
    """Independent staged binary32 fader and its distance from quantization ties."""
    f = lambda x: struct.unpack("<f", struct.pack("<f", x))[0]
    u = f(f(tick-title.start)/f(title.end-title.start))
    fi, fo = f(title.fade_in), f(title.fade_out)
    v = f(u/fi) if u < fi else f(f(1-u)/f(1-fo)) if u > fo else 1.
    scaled = f(f(f(255*v)*v)*f(3-f(2*v)))
    # These two fixed title points are far from an integer rounding boundary.
    margin = abs((scaled+.5)-round(scaled+.5))
    need(margin > .01, "selected flash factor approaches a quantization tie")
    return int(scaled+.5), margin
