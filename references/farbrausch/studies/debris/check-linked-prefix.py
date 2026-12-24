"""Detached two-cue ordinary Debris linkage witness; never edits a shipping graph."""
if not __debug__:
    raise SystemExit("Debris linkage witness requires assertions; disable -O and PYTHONOPTIMIZE.")

from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
TOOLS = REPO / "tools"
sys.path.insert(0, str(TOOLS))

import audio_song
import nw03_compiler as compiler
import nw13_audio
import nw20_composition as composition
import nw20_whole_film as whole

SAMPLE = REPO / "samples/debris-village-study"
CREDITS = HERE / "credits-street/credits-street.nwgraph"
OPENING = SAMPLE / "intro-clothes-01.nwgraph"
PROFILES = ((1920, 1080), (2560, 1440), (3840, 2160))


def source_tick(beat):
    # Source Buzz transport uses eight 1687-sample rows per beat at 44100 Hz.
    return (beat * 8 * 1687 * 48000 + 44100 - 1) // 44100


def validate_cli(path):
    done = subprocess.run(
        [sys.executable, "-B", str(TOOLS / "nodewerkc.py"), "validate", str(path), "--json"],
        capture_output=True, check=False, text=True, timeout=120,
    )
    return done.returncode, json.loads(done.stdout)


def make_prefix(folder):
    first, join, end = map(source_tick, (32, 48, 64))
    assert (first, join, end) == (470065, 705098, 940130)
    offset = join - first
    for graph in (OPENING, CREDITS):
        (folder / graph.name).write_bytes(graph.read_bytes())
    # Same independently admitted clock-only marker semantics, duration local
    # to this proof (not a second shipped clock or soundtrack).
    song = json.loads((SAMPLE / "silent-clock.song.json").read_bytes())
    events = [note for track in song["tracks"] for note in track["notes"]]
    assert len(events) == 1 and events[0]["tick"] == events[0]["velocity"] == 0
    assert all(voice["gain"] == 0 for voice in song["instruments"])
    song["duration_ticks"] = end
    raw = json.dumps(song, sort_keys=True).encode()
    (folder / "test-clock.song.json").write_bytes(raw)
    score = nw13_audio.compile_to_nwas(song)
    assert audio_song.decode_song(score)["duration_ticks"] == end

    # A true ordinary prefix: opening's actual 0-48 child then the already
    # authored source Event55 from its middle. Do not shift later cues, add
    # Glare, pad gaps, or alter the production master in this witness.
    stock = (SAMPLE / "debris-village-study.nwgraph").read_text()
    header = stock.split("\nnode ", 1)[0]
    opening = "\nnode intro_clothes_01 " + stock.split("\nnode intro_clothes_01 ", 1)[1].split("\nnode ", 1)[0]
    assert f"param duration {join}" in opening
    text = header + opening + f'''
node clips nw.film.clip_begin@1.0.0 frequency=initialization residency=logical
node clock nw.film.clock@1.0.0 frequency=initialization residency=logical
node event55 nw.film.clip@1.0.0 frequency=initialization residency=logical
  param duration {end - join}
  param local_start {offset}
  param label "Source credits beats 48-64"
  param production {CREDITS.name}
  input previous intro_clothes_01.out
node score nw.film.score@1.0.0 frequency=initialization residency=logical
  param sha256 {sha256(score).hexdigest()}
  param source test-clock.song.json
node sequence nw.film.compose@1.0.0 frequency=initialization residency=logical
  input clips event55.out
  input clock clock.out
  input score score.out
  input titles titles.out
node titles nw.film.title_begin@1.0.0 frequency=initialization residency=logical
'''
    master = folder / "test-prefix.nwgraph"
    master.write_text(text, encoding="utf-8")
    return master, text, join, end, offset, sha256(score).hexdigest()


def operands(command):
    return tuple(op.value for op in command.operands)


def cue_blocks(commands):
    blocks = []
    for command in commands:
        if command.opcode == "frame.select_cue":
            blocks.append([])
        assert blocks, "each ordinary frame block must start with its cue selector"
        blocks[-1].append(command)
    return blocks


def verify_dispatches(block, shaders, ordinal, owner):
    # Recompute the active slots from command order, not the first table seen.
    # Ring a fresh map on root selection; a title dispatch consumes the atlas,
    # never the preceding cue's table, and it alone uses the global clock.
    slots, expected = {}, ["FilmPrepare", "FilmRefit", "CSMain", "FilmCompose"]
    roles = []
    global_clock = False
    for op in block:
        if op.opcode == "frame.set_root_signature":
            slots.clear()
        elif op.opcode == "frame.global_clock":
            global_clock = True
        elif op.opcode == "frame.set_descriptor_table":
            slot, kind, resource = operands(op)
            assert kind == "cbv_srv_uav"
            slots[slot] = resource
        elif op.opcode == "frame.dispatch":
            shader_id = operands(op)[-1]
            assert 1 <= shader_id <= len(shaders), "invalid dispatch shader index"
            shader = shaders[shader_id - 1]
            assert len(roles) < len(expected) and shader.entry_point == expected[len(roles)], "wrong dispatch role"
            role = shader.entry_point
            roles.append(role)
            assert slots.get(1) == whole.OUTPUT, "wrong output bound at dispatch"
            if role == "FilmCompose":
                assert global_clock and shader is shaders[-1] and slots.get(2) == whole.ATLAS, "wrong compositor bindings or clock"
            else:
                assert not global_clock and shader.specialization_id == f"cue_{ordinal:02d}.{role}", "foreign cue role"
                assert slots.get(2) == owner and slots.get(3) == whole.PREPARED, "wrong scene/scratch bound at dispatch"
    assert roles == expected, "missing dispatch role"


def require_rejection(check, expected):
    try:
        check()
    except AssertionError as error:
        if str(error) != expected:
            raise
    else:
        raise AssertionError(f"mutation should have failed: {expected}")


def assert_link_program(master, film, join, end, offset):
    expected_ranges = ((0, join, 0), (join, end, offset))
    for extent in PROFILES:
        atlas = whole.overlay_atlas(film, extent)
        resources, params, init, frame, _, shaders, scratch = whole.lower_program(master, film, atlas, extent)
        blocks = cue_blocks(frame)
        assert tuple(operands(block[0]) for block in blocks) == expected_ranges
        params_by_id = {p.parameter_id: p for p in params}
        res_by_id = {r.resource_id: r for r in resources}
        assert set(p.parameter_id for p in params if p.type == "film_scene_v1") == {16, 17}
        assert [p.value for p in params if p.parameter_id == whole.ATLAS] == [atlas]
        assert scratch and res_by_id[whole.PREPARED].size_bytes == scratch
        assert res_by_id[whole.OUTPUT].size_bytes == 16 * extent[0] * extent[1]
        assert len({sha256(params_by_id[i].value).digest() for i in (16, 17)}) == 2

        # Whole composition, not single-child lowering: selectors, two
        # distinct packed owners, init uploads, prepared/refit/primary
        # dispatch per cue, one shared terminal compositor, then present.
        for ordinal, block in enumerate(blocks):
            owner = 16 + ordinal
            params = params_by_id[owner]
            assert res_by_id[owner].size_bytes == len(params.value)
            assert sum(i.opcode == "init.upload_resource" and operands(i) == (owner,) for i in init) == 1
            verify_dispatches(block, shaders, ordinal, owner)
            assert block[-1].opcode == "frame.present" and operands(block[-1]) == (whole.OUTPUT,)

        # Inject a later foreign descriptor after the genuine first binding;
        # also cross the actual shader peer, while preserving the entry name.
        block = blocks[1]
        dispatch = [i for i, op in enumerate(block) if op.opcode == "frame.dispatch"]
        wrong_owner = block[:dispatch[1]] + [whole.table(2, 16)] + block[dispatch[1]:]
        require_rejection(lambda: verify_dispatches(wrong_owner, shaders, 1, 17), "wrong scene/scratch bound at dispatch")
        old = block[dispatch[1]]
        foreign_refit, = (i for i, shader in enumerate(shaders, 1)
                           if shader.specialization_id == "cue_00.FilmRefit")
        changed = replace(old, operands=(*old.operands[:-1], replace(old.operands[-1], value=foreign_refit)))
        wrong_shader = block[:dispatch[1]] + [changed] + block[dispatch[1]+1:]
        require_rejection(lambda: verify_dispatches(wrong_shader, shaders, 1, 17), "foreign cue role")
        assert len([b for b in blocks if operands(b[0])[0] <= join < operands(b[0])[1]]) == 1
        print(json.dumps({"extent": extent, "shader_roles": len(shaders), "scratch_bytes": scratch,
                          "scene_table_sha256": [sha256(params_by_id[i].value).hexdigest() for i in (16, 17)],
                          "ranges": expected_ranges}))


def main():
    with TemporaryDirectory(prefix="debris-link-prefix-") as tmp:
        folder = Path(tmp)
        master, text, join, end, offset, score_sha = make_prefix(folder)
        code, result = validate_cli(master)
        assert code == 0, result
        assert result["composition"] == {"clips": 2, "titles": 0, "score_end": end, "presentation_end": end}
        document = compiler.load_graph(master)
        film = composition.read(document)
        assert [(c.start, c.end, c.local_start) for c in film.clips] == [(0, join, 0), (join, end, offset)]
        assert [c.sources for c in film.clips] == [
            {"graph": sha256(g.read_bytes()).hexdigest()} for g in (OPENING, CREDITS)]
        assert_link_program(document, film, join, end, offset)

        # The stock reader owns source bounds, not authorial event timing.
        # An advancing zero-start structurally fits; prove it is observable.
        zero = folder / "test-wrong-advance.nwgraph"
        zero.write_text(text.replace(f"param local_start {offset}", "param local_start 0"), encoding="utf-8")
        wrong = composition.read(compiler.load_graph(zero))
        assert wrong.clips[1].local_start == 0 and wrong.clips[1] != film.clips[1]
        from nw13_film import FrameOracle
        child = compiler.load_graph(CREDITS)
        oracle = FrameOracle(child, child.nodes["film"])
        from math import isinf, isfinite
        p = (743, 60, 744, 61)
        assert isfinite(oracle.sample(film.clips[1].local_start, p)[1][0])
        assert isinf(oracle.sample(wrong.clips[1].local_start, p)[1][0])

        for name, changed, reason in (
            ("test-overrun", text.replace(f"param local_start {offset}", f"param local_start {offset+1}"), "clip window exceeds"),
            ("test-stale-score", text.replace(score_sha, "0" * 64), "procedural score fails"),
        ):
            bad = folder / (name + ".nwgraph")
            bad.write_text(changed, encoding="utf-8")
            code, result = validate_cli(bad)
            assert code != 0 and reason in json.dumps(result), result
        print("PASS: actual CLI; full two-cue stock lowering FHD/QHD/UHD; real source-clock visibility; two input and two dispatch refusals per applicable path.")


if __name__ == "__main__":
    main()
