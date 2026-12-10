"""Portable authority/stop-condition tests, with no synthetic GPU success claim."""

from dataclasses import replace
from fractions import Fraction
from pathlib import Path
import json
import subprocess
import sys
import textwrap
import time

import pytest

from test_nw03_compiler_fixture import make_dxil_container
from test_nw20_cue_package_wire import _exercise_readers, _frame_change, _set_u32, _with_param, _with_value

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools/ci"))
import nw45_rounded_rect_native as native


@pytest.fixture(scope="module")
def source_control():
    before = subprocess.check_output(["git", "cat-file", "blob", native.BEFORE_BLOB], cwd=ROOT)
    assert native.digest(before) == native.BEFORE_SHA
    after = (ROOT/native.SOURCE).read_bytes()
    control, old_course = native.swatch_source(before, after)
    rows = native.intervals(control,old_course)
    return before,after,control,rows


def _ideal_frame(rows):
    raw = bytearray(native.FLOAT4.pack(0,0,0,1)*native.WIDTH*native.HEIGHT)
    for row in rows:
        for x,y in row["pixels"]:
            native.FLOAT4.pack_into(raw,16*(y*native.WIDTH+x),*map(lambda v:float(Fraction(v)),row["ideal"]),1)
    return raw


def test_exact_swatch_intervals_and_full_frame_scan(tmp_path,source_control):
    *_,rows = source_control
    assert len(rows) == 16
    assert len({tuple(p) for row in rows for p in row["pixels"]}) == 144
    assert max(float(Fraction(v)) for row in rows for v in row["tolerance"]) == pytest.approx(.0012660753369299462)
    for k in ("quartic_margin","zero_row_margin"):
        assert max(Fraction(row[k]) for row in rows) > Fraction(1,10)
    raw = _ideal_frame(rows)
    capture = tmp_path/"tick_0.rgba32f"
    capture.write_bytes(raw)
    assert native.capture_frame(tmp_path,0,rows) == {
        "raw_sha256":native.digest(raw),"png_sha256":native.digest((tmp_path/"presented.png").read_bytes()),
        "bytes":230400,"finite_opaque_pixels":14400,"tested_roi_pixels":144}
    for pixel,expected in (((float("nan"),0,0,1),"nonfinite RGB"), ((0,0,0,.99),"nonopaque alpha")):
        capture.write_bytes(native.FLOAT4.pack(*pixel)+raw[16:])
        with pytest.raises(ValueError,match=expected):
            native.capture_frame(tmp_path,0,rows)
    x,y = rows[-1]["pixels"][-1]
    native.FLOAT4.pack_into(raw,16*(y*native.WIDTH+x),1,0,0,1)
    capture.write_bytes(raw)
    with pytest.raises(ValueError,match="phase_15 RGB outside"):
        native.capture_frame(tmp_path,0,rows)


def test_observer_uses_stock_source_lowering_and_rejects_non_observers(tmp_path,source_control):
    before,after,control,_ = source_control
    for label, raw in (("swatches",control),("room-before",native.room_observer(before)),
                      ("room-after",native.room_observer(after))):
        path = tmp_path/f"{label}.nwgraph"
        path.write_bytes(raw)
        doc,program = native.observer_source(path)
        atlas = native.whole.overlay_atlas(program,native.EXTENT,observer=True)
        assert len(atlas) == 28 and not program.titles and len(program.clips) == 1
        if label != "swatches":
            _,_,scene,opts = native.parsed(raw)
            shot, = scene["cameras"][0]["shots"]
            assert shot["position"] == native.NEAR_POSITION and shot["target"] == native.NEAR_TARGET
            assert shot["projection"]["fov_degrees"] == 52
            assert len(scene["objects"]) == 200 and len(scene["lights"]) == 6
            assert (opts["rendering"]["width"],opts["rendering"]["height"]) == native.EXTENT
            tick = dict(native.ARM_TICKS)[label]
            cue, = program.clips
            assert (cue.start,cue.end,cue.local_start) == (0,624000,0)
            assert cue.start <= tick < cue.end and tick-cue.start+cue.local_start == 540000
            assert shot["start_tick"] <= tick < shot["end_tick"]
        *_, frame, _, shaders, _ = native.whole.lower_program(doc,program,atlas,native.EXTENT,observer=True)
        assert [r.entry for r in native.resolve(frame,shaders,tuple(native.authored_cues(program)),
                known_markers=native.known_material_markers())] == ["FilmPrepare","FilmRefit","CSMain"]
    with pytest.raises(ValueError,match="supported whole-film render profile"):
        native.whole.export(doc,tmp_path/"ordinary",render_profile="160x90")
    with pytest.raises(ValueError,match="unsupported whole-film output raster"):
        native.whole.overlay_atlas(program,native.EXTENT)
    for wrong in (replace(program,clips=program.clips*2),replace(program,titles=(object(),)),
                  replace(program,credit="A coda"),replace(program,width=161),
                  replace(program,clips=(replace(program.clips[0],local_start=1),))):
        with pytest.raises(ValueError,match="one untitled 160x90 observer"):
            native.whole.overlay_atlas(wrong,native.EXTENT,observer=True)
    with pytest.raises(ValueError,match="observer requires its empty CFA1 atlas"):
        native.whole.lower_program(doc,program,atlas+b"\x00"*4,native.EXTENT,observer=True)
    doc,program = native.observer_source(tmp_path/"room-after.nwgraph")
    wrong_source = replace(program.clips[0],graph=after.decode())
    with pytest.raises(ValueError,match="composition clip has unsupported output"):
        native.whole.lower_program(doc,replace(program,clips=(wrong_source,)),atlas,native.EXTENT,observer=True)


def test_observer_python_and_cpp_wire_shape(tmp_path,source_control,monkeypatch):
    _,_,control,_ = source_control
    path = tmp_path/"swatches.nwgraph"
    path.write_bytes(control)
    doc,program = native.observer_source(path)
    atlas = native.whole.overlay_atlas(program,native.EXTENT,observer=True)
    monkeypatch.setattr(native.compiler,"resolve_dxc",lambda _: Path(__file__))
    monkeypatch.setattr(native.compiler,"query_dxc_version",lambda _: "portable wire fixture")
    monkeypatch.setattr(native.compiler,"compile_generated_shader",
                        lambda *_,**__: {"blob":make_dxil_container()})
    raw,*_ = native.whole.compile_whole(doc,program,atlas,dxc=None,cache_dir=None,optimization="O2",
        allow_unpinned_dxc=True,stage=tmp_path,render_extent=native.EXTENT,observer=True)
    model = native.nwp.decode_package(raw,allow_dev=True)
    change = lambda offset,value: _with_param(raw, model, "nw.buffer.init.8", lambda b:_set_u32(b,offset,value))
    # Construct otherwise ordinary two-cue bytes through the real lowering.
    # Temporarily disable only the two observer gate checks in this fixture.
    cue, = program.clips
    split = replace(program,clips=(replace(cue,end=1),replace(cue,node="second",start=1)))
    with monkeypatch.context() as draft:
        draft.setattr(native.whole,"_require_observer",lambda *_:None)
        draft.setattr(native.nwp,"_validate_cue_film",lambda *_:None)
        multi,*_ = native.whole.compile_whole(doc,split,atlas,dxc=None,cache_dir=None,optimization="O2",
            allow_unpinned_dxc=True,stage=tmp_path,render_extent=native.EXTENT,observer=True)
    wrong_params = tuple(replace(p,phase="frame") if p.type=="film_overlay_v1" else p for p in model.parameters)
    with monkeypatch.context() as draft:
        draft.setattr(native.nwp,"validate_package_model",lambda *_:[])
        phase = native.nwp.encode_package(replace(model,parameters=wrong_params))
    _exercise_readers(tmp_path,[
        ("observer",raw,None),
        ("multi-cue",multi,"package_film_cue_schedule"),
        ("wrong-atlas-phase",phase,"package_film_overlay"),
        ("non-empty",change(4,1),"package_film_overlay"),
        ("coda",change(12,program.end+1),"package_film_overlay"),
        ("unknown-extent",change(20,161),"package_film_overlay"),
        ("local-offset",_frame_change(raw,model,0,lambda op:_with_value(op,2,1)),"package_film_cue_schedule"),
    ])


_FAKE_READER = '''
import hashlib,json, pathlib,sys
args = sys.argv[1:]
def opt(name):
    return args[args.index(name)+1]
arm = pathlib.Path(opt('--capture-dir'))
package = hashlib.sha256(pathlib.Path(opt('--package')).read_bytes()).hexdigest()
mode = (arm.parent/'mode').read_text()
with (arm.parent/'calls').open('a') as log:
    print(arm.name, file=log, flush=True)
    assert args.count('--allow-software-adapter') == 1 and '--session' in args
    adapter = dict(adapter_vendor_id=1,adapter_device_id=2,adapter_subsystem_id=3,adapter_luid_low=4,
                   adapter_luid_high=-1,adapter_is_software=True,driver_version='1',windows_build_number=26100)
    if mode == 'adapter' and arm.name == 'room-before':
        adapter['adapter_device_id'] = 7
    def emit(**kw):
        print(json.dumps(kw), flush=True)
    emit(event='ready',package_sha256=package,adapter_identity_queried=True,**adapter)
    command = sys.stdin.readline().strip()
    print(command, file=log, flush=True)
    if command == 'quit':
        emit(event='shutdown',ok=True,fence_retired=True,session_renders=0)
        sys.exit(0)
    assert command.startswith('render ')
    tick = int(command.split()[1])
    if mode == 'timeout' and arm.name == 'swatches':
        import time
        time.sleep(120)
    p = arm/f'tick_{tick}.rgba32f'
    p.write_bytes((arm/'frame-input.rgba32f').read_bytes())
    pathlib.Path(opt('--stats-json')).write_text(json.dumps(dict(**adapter,session_renders=1,
        fence_retired=mode != 'fence',width=160,height=90,adapter_identity_queried=True,package_sha256=package)))
    emit(event='rendered',ok=True,tick=tick,capture=True,stats=True,exit_code=0)
    command = sys.stdin.readline().strip()
    print(command, file=log, flush=True)
    assert command == 'quit'
    emit(event='shutdown',ok=True,fence_retired=True,session_renders=1)
'''


@pytest.mark.parametrize("mode,error,commands",[
    ("valid",None,["swatches","render 0","quit","room-before","render 540000","quit","room-after","render 540000","quit"]),
    ("bare-control","RGB outside",["swatches","render 0","quit"]),
    ("fence","stock stats disagree",["swatches","render 0","quit"]),
    ("adapter","changed observed adapters",["swatches","render 0","quit","room-before","quit"]),
    ("timeout","did not acknowledge",["swatches","render 0"]),
], ids=("three-sessions","failed-eligibility","unretired-fence","adapter-drift","outstanding-timeout"))
def test_stock_protocol_one_render_each_and_stop_first_failure(tmp_path,source_control,monkeypatch,mode,error,commands):
    *_, rows = source_control
    reader = tmp_path/"fake_reader.py"
    reader.write_text(textwrap.dedent(_FAKE_READER),encoding="utf-8")
    (tmp_path/"mode").write_text(mode,encoding="utf-8")
    host = subprocess.Popen
    monkeypatch.setattr(native.subprocess,"Popen",lambda argv,**kw:host([sys.executable,*argv],**kw))
    outcome = {}
    for label,tick in native.ARM_TICKS:
        directory = tmp_path/label
        directory.mkdir()
        (directory/"input.nwp").write_bytes(label.encode())
        if label == "swatches" and mode != "bare-control":
            raw = _ideal_frame(rows)
        else:
            raw = native.FLOAT4.pack(0,0,0,1)*native.WIDTH*native.HEIGHT
        (directory/"frame-input.rgba32f").write_bytes(raw)
        outcome[label] = {"status":"pending","package":native.identity(directory/"input.nwp")}
    args = (reader,tmp_path,rows,outcome,native.identity(reader))
    if mode == "timeout":
        monkeypatch.setattr(native,"HOST_SECONDS",1.)
        monkeypatch.setattr(native,"CLEANUP_SECONDS",1.)
    started=time.monotonic()
    if error:
        with pytest.raises((ValueError,TimeoutError),match=error):
            native.capture_all(*args)
        assert outcome["room-after"]["status"] == "pending"
    else:
        native.capture_all(*args)
        assert [o["frame"]["tested_roi_pixels"] for o in outcome.values()] == [144,0,0]
        assert all(o["status"] == "passed" and o["process_exit"] == 0 for o in outcome.values())
    assert (tmp_path/"calls").read_text().splitlines() == commands
    if mode == "timeout":
        assert time.monotonic()-started < 3.
