"""Portable authority/stop-condition tests, with no synthetic GPU success claim."""

from dataclasses import replace
from fractions import Fraction
from pathlib import Path
import json
import struct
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


HISTORICAL_AFTER_REVISION = "a875904884f52fc455e301bd6efb0287c161e6c7"
HISTORICAL_AFTER_BLOB = "ccd87c76fec99577d6afba09387ce737b54fc155"
HISTORICAL_REGISTERED_REVISION = "103c4ea34ad31d09fbcc56ab13a8f8606fe01bea"


def _historical_after():
    # Portable protocol controls use the reviewed material comparison, not
    # the current authored gallery. Keep both the Git identity and the bytes.
    ref = f"{HISTORICAL_AFTER_REVISION}:{native.SOURCE}"
    blob = subprocess.check_output(["git", "rev-parse", "--verify", ref], cwd=ROOT).decode().strip()
    assert blob == HISTORICAL_AFTER_BLOB, "historical Stairwell After Git blob differs"
    after = subprocess.check_output(["git", "cat-file", "blob", blob], cwd=ROOT)
    assert native.digest(after) == native.LIVE_AFTER_SHA, "historical Stairwell After bytes differ"
    return after


def _source_controls(after):
    before = subprocess.check_output(["git", "cat-file", "blob", native.BEFORE_BLOB], cwd=ROOT)
    assert native.digest(before) == native.BEFORE_SHA
    control, old_course = native.swatch_source(before, native.material_comparison_after(after))
    rows = native.intervals(control,old_course)
    return before,after,control,rows


@pytest.fixture(scope="module")
def source_control():
    return _source_controls(_historical_after())


@pytest.fixture(scope="module")
def live_source_control():
    from nw45_point_shadow_source import calibration_source, current_relief_projection, historical_projection

    # Current relief and archived material/camera calibration are distinct.
    current_relief_projection((ROOT/native.SOURCE).read_bytes())
    return _source_controls(historical_projection(calibration_source()))


def _stage_historical_cli_source(tmp_path, monkeypatch):
    from nw45_point_shadow_source import LIVE_SHA

    # The CLI independently reopens the checkout gallery when recording its
    # source projection. Give the mocked CLI an exact historical checkout input.
    ref = f"{HISTORICAL_REGISTERED_REVISION}:{native.SOURCE}"
    raw = subprocess.check_output(["git", "show", ref], cwd=ROOT)
    assert native.digest(raw) == LIVE_SHA
    for name, data in ((native.SOURCE, raw),
                       (native.ISOLATED_ROI_PATH, (ROOT / native.ISOLATED_ROI_PATH).read_bytes())):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    monkeypatch.setattr(native, "ROOT", tmp_path)


def test_live_gallery_target_preserves_frozen_material_witnesses(live_source_control, monkeypatch):
    before, after, control, _ = live_source_control
    from nw45_point_shadow_source import CURRENT_BASE_SHA, CURRENT_RELIEF_SHA, current_relief_projection

    live = (ROOT/native.SOURCE).read_bytes()
    base = current_relief_projection(live)
    assert native.digest(live) == CURRENT_RELIEF_SHA
    assert native.digest(base) == CURRENT_BASE_SHA
    _, _, current_scene, current_prod = native.parsed(live)
    _, _, base_scene, base_prod = native.parsed(base)
    assert current_scene == base_scene
    current_solid = current_prod["solid_surface"]
    assert current_solid["version"] == 4
    current_solid["version"] = 3
    north = current_solid["materials"]["brick_terminal_north"]
    assert north["postlight"]["course"]["phase"] == [.09375,0]
    assert north.pop("rounded_relief") == dict(flat_half=[0,0],height=.45,inverse_edge=[3,5],phase_offset=[0,.03125])
    assert current_prod == base_prod
    with pytest.raises(ValueError, match="current relief source drift"):
        current_relief_projection(live.replace(b"hotel_screen", b"hotel_screen_changed", 1))
    historical = subprocess.check_output(
        ["git", "show", f"f34a48da10bf7c118a6ff5a118e65a49961279cf:{native.SOURCE}"], cwd=ROOT)
    assert native.digest(after) == "35f903f6c1739a428852acdab7a516a511fe54ef4a9f6deeb4a5171dff167b41"
    assert native.material_comparison_after(after) == historical
    doc, root, _, _ = native.parsed(after)
    native.film.admit_film(doc, root, portable_scene=True)
    assert control == native.swatch_source(before, historical)[0]
    assert native.digest(control) == "3ffeec12cbf504879d66ecafa5508f72e991951bbc49a295e972e59370b85688"
    assert native.room_observer(after) == native.room_observer(historical)
    assert native.digest(native.room_observer(after)) == native.ISOLATED_NEAR["after"]
    roi = native.frozen_wall_roi((ROOT/native.ISOLATED_ROI_PATH).read_bytes())
    isolated = native.isolated_wall_source(after, "after", roi)
    assert native.digest(isolated) == "8671026a795efbd18895f43812afbd9d0004da88cfbbca0411b3b09fc8913f7a"
    with pytest.raises(ValueError, match="live after source drift"):
        native.material_comparison_after(historical)
    with pytest.raises(ValueError, match="original source drift"):
        native.isolated_wall_source(historical, "after", roi)
    with pytest.raises(ValueError, match="outside the selected material"):
        native.swatch_source(before, after)

    def rejected_raw(raw, error):
        assert raw != after
        with monkeypatch.context() as pin:
            pin.setattr(native, "LIVE_AFTER_SHA", native.digest(raw))
            with pytest.raises(ValueError, match=error):
                native.material_comparison_after(raw)

    target = br'{\"interpolation\":\"smoothstep\",\"tick\":540000,\"value\":[-26.1,5.4,-7.76]}'
    assert after.count(target) == 1 and after.endswith(b"\n")
    for raw in (
        after.replace(br'\"far\":39', br'\"far\": 39', 1),
        after.replace(b"\n", b"\r\n"),
        after[:-1],
        after.replace(br'\"far\":39', br'\"far\":40,\"far\":39', 1),
        after.replace(br'\"id\":\"the_terminal_gallery\"',
                      br'\"id\":\"shadowed\",\"id\":\"the_terminal_gallery\"', 1),
    ):
        rejected_raw(raw, "differs beyond the reviewed target key")
    for raw_target in (
        target.replace(br'\"tick\":540000', br'\"tick\": 540000'),
        target.replace(br'\"value\":', br'\"value\":[-1,4,0],\"value\":'),
    ):
        rejected_raw(after.replace(target, raw_target), "unique raw target record")

    def rejected(edit, error):
        _, _, scene, production = native.parsed(after)
        terminal = scene["cameras"][0]["shots"][-1]
        edit(scene, production, terminal)
        raw = native.rewrite(after, {"  param scene": native.encode(native.encode(scene)),
                                     "  param production": native.encode(native.encode(production))})
        rejected_raw(raw, error)

    rejected(lambda s,p,t: s["cameras"][0]["shots"].append(t.copy()), "one terminal gallery shot")
    rejected(lambda s,p,t: t["target_track"]["keys"].append(t["target_track"]["keys"][2].copy()),
             "the reviewed target key")
    rejected(lambda s,p,t: t["target_track"]["keys"][2].update(tick=540001), "the reviewed target key")
    rejected(lambda s,p,t: t["target_track"]["keys"][2].update(value=[-26,5.4,-7.76]),
             "the reviewed target key")
    for edit in (
        lambda s,p,t: t["target_track"]["keys"][0].update(value=[-1,4,0]),
        lambda s,p,t: t["position_track"]["keys"][2].update(value=[-22,4.32,2.52]),
        lambda s,p,t: s["lights"][0].update(intensity=50),
        lambda s,p,t: s["objects"][0].update(geometry="box_north_terminal_masonry"),
        lambda s,p,t: p["solid_surface"]["materials"][native.RECEIVER]["bump"].update(height=.01),
    ):
        rejected(edit, "differs beyond the reviewed target key")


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
        draft.setattr(native.nwp,"_validate_cue_film",lambda *_,**__:None)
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
    assert args.count('--observe-native-failure') == 1
    assert args.count('--validation') == int(mode.startswith('validation'))
    adapter = dict(adapter_vendor_id=1,adapter_device_id=2,adapter_subsystem_id=3,adapter_luid_low=4,
                   adapter_luid_high=-1,adapter_is_software=True,driver_version='1',windows_build_number=26100)
    if mode == 'adapter' and arm.name == 'room-before':
        adapter['adapter_device_id'] = 7
    def emit(**kw):
        print(json.dumps(kw), flush=True)
    validation = 'NW_NATIVE_VALIDATION=enabled:1 callback:1'
    if mode in ('validation-rendered','validation-rejected','validation-duplicate','validation-bad-package'):
        print(validation,file=sys.stderr,flush=True)
    if mode == 'validation-duplicate':
        print(validation,file=sys.stderr,flush=True)
    if mode == 'validation-unavailable':
        print('NW_NATIVE_VALIDATION=enabled:1 callback:0',file=sys.stderr,flush=True)
    if mode == 'validation-malformed':
        print(validation+' ',file=sys.stderr,flush=True)
    if mode == 'validation-bad-package':
        package = '0'*64
    emit(event='ready',package_sha256=package,adapter_identity_queried=True,**adapter)
    command = sys.stdin.readline().strip()
    print(command, file=log, flush=True)
    if command == 'quit':
        emit(event='shutdown',ok=True,fence_retired=True,session_renders=0)
        sys.exit(0)
    assert command.startswith('render ')
    tick = int(command.split()[1])
    if mode == 'validation-rejected':
        print('NW_D3D12_MESSAGE=category=3 severity=1 id=99 description=synthetic queue rejection',
              file=sys.stderr,flush=True)
        emit(event='render-failed',ok=False,tick=tick,exit_code=51,device_removed=True)
        sys.exit(51)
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


@pytest.mark.parametrize("mode,error,rendered",[
    ("validation-rendered",None,True),
    ("validation-rejected","stock reader render or capture failed",True),
    ("validation-absent","did not report D3D12 validation readiness",False),
    ("validation-unavailable","did not register",False),
    ("validation-malformed","did not register",False),
    ("validation-bad-package","does not bind package",False),
    ("validation-duplicate","did not register|unexpected output",None),
], ids=("rendered","rejected","absent","unavailable","malformed","wrong-package","duplicate"))
def test_infoqueue_diagnostic_readiness_and_first_failure(tmp_path,monkeypatch,mode,error,rendered):
    reader = tmp_path/"fake_reader.py"
    reader.write_text(textwrap.dedent(_FAKE_READER),encoding="utf-8")
    (tmp_path/"mode").write_text(mode,encoding="utf-8")
    host = subprocess.Popen
    monkeypatch.setattr(native.subprocess,"Popen",lambda argv,**kw:host([sys.executable,*argv],**kw))
    folder = tmp_path/"room-before"
    folder.mkdir()
    package = folder/"input.nwp"
    package.write_bytes(b"diagnostic test only")
    (folder/"frame-input.rgba32f").write_bytes(native.FLOAT4.pack(0,0,0,1)*native.WIDTH*native.HEIGHT)
    result = {"package":native.identity(package)}
    args = (reader,package,folder,540000,(),None,time.monotonic()+2.,result)
    if error:
        with pytest.raises((ValueError,TimeoutError),match=error):
            native.capture_session(*args,validation=True)
    else:
        native.capture_session(*args,validation=True)
        assert result["frame"]["finite_opaque_pixels"] == 14400
    commands = (tmp_path/"calls").read_text().splitlines()
    assert commands.count("room-before") == 1 and commands.count("render 540000") <= 1
    if rendered is not None:
        assert ("render 540000" in commands) == rendered
    if mode == "validation-rejected":
        assert result["process_exit"] == 51 and "frame" not in result
        logs = (folder/"stderr.txt").read_text()
        assert "NW_D3D12_MESSAGE=category=3 severity=1 id=99 description=synthetic queue rejection" in logs
        assert result["observed_files"]["stderr.txt"] == native.identity(folder/"stderr.txt")
    if mode == "validation-duplicate":
        assert not result["validation_callback"]


def test_diagnostic_refuses_changed_recompiled_package(tmp_path,source_control,monkeypatch):
    before,*_ = source_control
    def fake_build(source,package,dxc,stage):
        package.write_bytes(b"not the archived package")
        return {"source_sha256":native.identity(source)["sha256"]}
    monkeypatch.setattr(native,"prepare_package",fake_build)
    monkeypatch.setattr(native,"build_reader",lambda *_,**__:pytest.fail("reader built before package identity matched"))
    body = {"arms":{"room-before":{"status":"pending"}}}
    with pytest.raises(ValueError,match="exact c669 failed package"):
        native.diagnose_room_before(before,tmp_path,tmp_path/"scratch",tmp_path/"dxc","a"*40,body)
    assert body["arms"]["room-before"]["source"]["sha256"] == native.FAILED_ROOM_SOURCE_SHA


def test_diagnostic_frame_does_not_replace_failed_qualification(tmp_path,source_control,monkeypatch):
    before,after,*_ = source_control
    _stage_historical_cli_source(tmp_path, monkeypatch)
    out,scratch,dxc = (tmp_path/name for name in ("out","scratch","dxc.exe"))
    for path in (dxc,dxc.with_name("dxcompiler.dll"),dxc.with_name("dxil.dll")):
        path.write_bytes(b"mock pinned tool")
    plan = {"nw45_rounded_rect_proof":True,"id":"plan","revision":"a"*40,"tree":"b"*40}
    monkeypatch.setenv("PLAN",json.dumps(plan))
    monkeypatch.setenv("GITHUB_RUN_ID","1")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT","1")
    monkeypatch.setattr(native.sys,"platform","win32")
    monkeypatch.setattr(native.sys,"argv",["probe","--directory",str(out),"--scratch",str(scratch),
                                           "--dxc",str(dxc),"--diagnose-room-before"])
    monkeypatch.setattr(native.rs,"git",lambda _,cmd,key:({"HEAD":plan["revision"],"HEAD^{tree}":plan["tree"]}[key].encode()
                                                          if cmd == "rev-parse" else b"setup"))
    monkeypatch.setattr(native.stock,"FIXED_DXC_EXE",native.digest(dxc.read_bytes()))
    monkeypatch.setattr(native.compiler,"query_dxc_version",lambda _:"mock tool")
    monkeypatch.setattr(native,"source_pair",lambda *_:(before,after))
    monkeypatch.setattr(native,"capture_all",lambda *_,**__:pytest.fail("ordinary qualification was launched"))
    def observe(before_graph,dest,work,compiler,revision,receipt):
        assert (before_graph,dest,work,compiler,revision) == (before,out,scratch,dxc,plan["revision"])
        receipt["arms"]["room-before"]["status"] = "rendered under validation"
    monkeypatch.setattr(native,"diagnose_room_before",observe)

    assert native.main() == 1
    receipt = json.loads((out/"receipt.json").read_bytes())
    assert receipt["role"] == native.DIAGNOSTIC_ROLE
    assert receipt["status"] == "failed" and receipt["qualification"] == "failed at c669"
    assert receipt["diagnostic_against"] == native.FAILED_ROOM_ARTIFACT
    assert list(receipt["arms"]) == ["room-before"]
    assert receipt["arms"]["room-before"]["status"] == "rendered under validation"


def test_isolated_witness_keeps_peer_steps_and_required_completion():
    workflow = (ROOT/".github/workflows/ci.yml").read_text()
    job = workflow.split("\n  windows-native-proofs:\n",1)[1].split("\n  native-artifacts:\n",1)[0]
    steps = job.split("\n    - ")
    def step_index(label):
        matches = [i for i,block in enumerate(steps) if label in block]
        assert len(matches) == 1
        return matches[0]

    verify = step_index("id: planned_native_source")
    setup = step_index("id: pinned_native_setup")
    observe = step_index("id: nw45_isolated_observation")
    upload = step_index("id: isolated_wall")
    profile = step_index("name: profile-windows-native-proofs")
    complete = step_index("Record exact-source completion")
    assert verify < setup < observe < upload < profile < complete
    assert "steps.planned_native_source.outcome == 'success'" in steps[observe]
    assert "steps.pinned_native_setup.outcome == 'success'" in steps[observe]
    assert "!cancelled()" in steps[observe] and "--isolated-wall" in steps[observe]
    assert "continue-on-error" not in steps[observe] and "if:" not in steps[complete]
    assert "always()" in steps[upload] and "nw45_isolated_observation.outcome == 'failure'" in steps[upload]
    assert "github.run_attempt" in steps[upload] and "steps.isolated_wall.outputs.artifact-id" in job
    assert "NW45_INFOQUEUE_DIAGNOSTIC" not in job and "--diagnose-room-before" not in job
    assert "Seal generated payload" in workflow.split("\n  native-artifacts:\n",1)[1]
    for name in ("Run required NW-04 native lifecycle", "Anchor Work Graphs delivery digest"):
        assert job.index(name) < job.index("id: nw45_isolated_observation")


def _isolated_wall_frames(before, after):
    raw_roi = (ROOT/native.ISOLATED_ROI_PATH).read_bytes()
    roi = native.frozen_wall_roi(raw_roi)
    sources = {"before": native.isolated_wall_source(before,"before",roi),
               "after": native.isolated_wall_source(after,"after",roi)}
    _,_,_,production = native.parsed(sources["after"])
    production["solid_surface"]["materials"][native.RECEIVER]["postlight"]["course"]["row_step"] = [0,0]
    sources["zero-row"] = native.rewrite(sources["after"],{"  param production": native.encode(native.encode(production))})
    assert {name:native.digest(source) for name,source in sources.items()} == roi["source_sha256"]
    frames, depths = {}, {}
    for name, source in sources.items():
        doc,root,_,_ = native.parsed(source)
        rgba,depth,_ = native.film.FrameOracle(doc,root).sample(roi["tick"])
        frames[name] = struct.pack(f"<{len(rgba)}f",*rgba)
        depths[name] = depth
    assert depths["before"] == depths["after"] == depths["zero-row"]
    return roi, sources, frames


@pytest.fixture(scope="module")
def isolated_wall_frames(source_control):
    before, after, *_ = source_control
    return _isolated_wall_frames(before, after)


def test_isolated_wall_filter_preserves_actual_context_and_rejects_source_drift(live_source_control):
    before,after,*_ = live_source_control
    raw_roi = (ROOT/native.ISOLATED_ROI_PATH).read_bytes()
    roi = native.frozen_wall_roi(raw_roi)
    assert roi["point_count"] == 8 and roi["absolute_rgb_tolerance"] == .005 and roi["alpha"] == 1
    assert {tuple(row["pixel"]) for row in roi["rows"]} == {
        (24,18),(104,18),(24,68),(104,68),(65,21),(116,21),(23,66),(14,21)}
    for arm, original in (("before",before),("after",after)):
        near = native.room_observer(original)
        _,_,full_scene,full_prod = native.parsed(near)
        filtered = native.isolated_wall_source(original,arm,roi)
        doc,root,scene,production = native.parsed(filtered)
        assert len(doc.nodes) == 4 and len(full_scene["objects"]) == 200 and len(scene["objects"]) == 1
        assert scene["objects"][0] == next(item for item in full_scene["objects"]
                                           if item["id"] == native.ISOLATED_WALL)
        assert tuple(scene["materials"]) == tuple(item for item in full_scene["materials"]
                                                   if item["id"] == native.RECEIVER)
        assert {k:v for k,v in scene.items() if k not in ("objects","materials")} == {
            k:v for k,v in full_scene.items() if k not in ("objects","materials")}
        assert {k:v for k,v in production.items() if k != "solid_surface"} == {
            k:v for k,v in full_prod.items() if k != "solid_surface"}
        assert production["solid_surface"]["materials"] == {
            native.RECEIVER:full_prod["solid_surface"]["materials"][native.RECEIVER]}
        (_,_,_,_,_,_),dispatch,_ = native.film.admit_film(doc,root,portable_scene=True)
        assert dispatch.extent == native.EXTENT
        assert scene["cameras"][0]["shots"][0]["start_tick"] <= roi["tick"] < scene["cameras"][0]["shots"][0]["end_tick"]
    for raw, arm in ((after,"before"),(before.replace(b"5.73",b"5.74"),"before"),
                     (after.replace(b"1.2",b"1.3",1),"after")):
        with pytest.raises(ValueError,match="original source drift"):
            native.isolated_wall_source(raw,arm,roi)
    with pytest.raises(ValueError,match="reviewed table"):
        native.frozen_wall_roi(raw_roi.replace(b"0.005",b"0.1",1))


def test_isolated_wall_actual_cpu_rays_and_stale_v2_and_zero_rows(live_source_control,tmp_path):
    before, after, *_ = live_source_control
    roi, _, frames = _isolated_wall_frames(before, after)
    for arm in ("before","after"):
        folder = tmp_path/f"room-{arm}"
        folder.mkdir()
        (folder/f"tick_{roi['tick']}.rgba32f").write_bytes(frames[arm])
        checked = native.capture_frame(folder,roi["tick"],(),wall_roi=roi)
        assert checked["finite_opaque_pixels"] == 14400
        assert checked["isolated_wall_rgb"]["rejected_pixels"] == []
        assert checked["isolated_wall_rgb"]["tested_pixels"] == 8
        assert checked["isolated_wall_rgb"]["max_absolute_rgb_error"] < .00006
    assert native.wall_pixel_result(frames["before"],"after",roi)["rejected_pixels"] == [
        row["pixel"] for row in roi["rows"] if row["kind"] == "joint"]
    assert native.wall_pixel_result(frames["zero-row"],"after",roi)["rejected_pixels"] == [
        row["pixel"] for row in roi["rows"] if row["kind"] == "brick"]
    # A pixel outside the ROI still belongs to the full-frame alpha/finite gate.
    (folder/f"tick_{roi['tick']}.rgba32f").write_bytes(native.FLOAT4.pack(0,0,0,.5)+frames["after"][16:])
    with pytest.raises(ValueError,match="nonopaque alpha"):
        native.capture_frame(folder,roi["tick"],(),wall_roi=roi)


@pytest.mark.parametrize("stale_after",(False,True),ids=("ordinary-wall","stale-v2"))
def test_isolated_wall_protocol_retains_first_capture_and_rejects_stale_after(
        tmp_path,source_control,isolated_wall_frames,monkeypatch,stale_after):
    *_, rows = source_control
    roi,_,frames = isolated_wall_frames
    reader = tmp_path/"fake_reader.py"
    reader.write_text(textwrap.dedent(_FAKE_READER),encoding="utf-8")
    (tmp_path/"mode").write_text("ordinary",encoding="utf-8")
    host = subprocess.Popen
    monkeypatch.setattr(native.subprocess,"Popen",lambda argv,**kw:host([sys.executable,*argv],**kw))
    outcomes = {}
    for label,tick in native.ARM_TICKS:
        folder = tmp_path/label
        folder.mkdir()
        package = folder/"input.nwp"
        package.write_bytes(label.encode())
        arm = label.removeprefix("room-")
        frame = _ideal_frame(rows) if label == "swatches" else frames["before" if stale_after else arm]
        (folder/"frame-input.rgba32f").write_bytes(frame)
        outcomes[label] = {"status":"pending","package":native.identity(package)}
    args = (reader,tmp_path,rows,outcomes,native.identity(reader))
    if stale_after:
        with pytest.raises(ValueError,match="after RGB outside frozen tolerance"):
            native.capture_all(*args,wall_roi=roi)
        assert "frame" not in outcomes["room-after"]
        assert outcomes["room-after"]["observed_files"]["tick_540000.rgba32f"]["sha256"] == native.digest(frames["before"])
    else:
        native.capture_all(*args,wall_roi=roi)
        assert outcomes["room-after"]["status"] == "passed"
    assert outcomes["swatches"]["frame"]["tested_roi_pixels"] == 144
    before = outcomes["room-before"]
    control = before["stale_before_against_after"]
    assert control["input_raw_sha256"] == before["frame"]["raw_sha256"] == native.digest(frames["before"])
    assert control["rejected_pixels"] == [row["pixel"] for row in roi["rows"] if row["kind"] == "joint"]
    assert (tmp_path/"calls").read_text().splitlines() == [
        "swatches","render 0","quit","room-before","render 540000","quit","room-after","render 540000","quit"]


def test_isolated_wall_retains_exact_existing_reader_artifacts(tmp_path):
    work,folder = tmp_path/"work",tmp_path/"observation"
    paths = native.stock.reader_files(work/"runtime",work/"reader")
    record = {"build_profile":"release","outputs":{}}
    for name,path in paths.items():
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(name.encode())
        record["outputs"][name] = native.identity(path)
    native.retain_isolated_reader(folder,work,record)
    assert set(record["retained_inventory"]) == {f"reader/{name}" for name in paths}
    assert {name:native.identity(folder/name) for name in record["retained_inventory"]} == record["retained_inventory"]
    paths[native.stock.READER].write_bytes(b"substituted reader")
    with pytest.raises(ValueError,match="build output changed"):
        native.retain_isolated_reader(tmp_path/"foreign",work,record)


def test_isolated_wall_cli_binds_receipt_to_current_plan_and_reader(tmp_path,source_control,monkeypatch):
    before,after,*_ = source_control
    _stage_historical_cli_source(tmp_path, monkeypatch)
    directory,scratch,dxc = (tmp_path/name for name in ("observation","scratch","dxc.exe"))
    for path in (dxc,dxc.with_name("dxcompiler.dll"),dxc.with_name("dxil.dll")):
        path.write_bytes(b"fixture tool")
    plan = {"nw45_rounded_rect_proof":True,"id":"fixture-plan","revision":"a"*40,"tree":"b"*40}
    monkeypatch.setenv("PLAN",json.dumps(plan))
    monkeypatch.setenv("GITHUB_RUN_ID","19")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT","2")
    monkeypatch.setattr(native.sys,"platform","win32")
    monkeypatch.setattr(native.sys,"argv",["probe","--directory",str(directory),"--scratch",str(scratch),
                                           "--dxc",str(dxc),"--isolated-wall"])
    monkeypatch.setattr(native.rs,"git",lambda _,cmd,key:({"HEAD":plan["revision"],"HEAD^{tree}":plan["tree"]}[key].encode()
                                                          if cmd == "rev-parse" else b"setup"))
    monkeypatch.setattr(native.stock,"FIXED_DXC_EXE",native.identity(dxc)["sha256"])
    monkeypatch.setattr(native.compiler,"query_dxc_version",lambda _:"fixture toolchain")
    monkeypatch.setattr(native,"source_pair",lambda *_:(before,after))

    def prepare(graph,package,*_):
        package.write_bytes(b"fixture-package/" + graph.read_bytes())
        return {"source_sha256":native.identity(graph)["sha256"],
                "shaders":[{"entry":name} for name in ("FilmPrepare","FilmRefit","CSMain","FilmCompose")]}

    def build(revision,compiler,work):
        assert (revision,compiler,work) == (plan["revision"],dxc,scratch)
        paths = native.stock.reader_files(work/"runtime",work/"reader")
        for name,path in paths.items():
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(name.encode())
        return paths[native.stock.READER], {"build_profile":"release",
            "source_closure":{"files":159,"sha256":"a"*64},
            "outputs":{name:native.identity(path) for name,path in paths.items()}}

    def capture(reader,folder,rows,arms,reader_identity,*,wall_roi):
        assert reader_identity == native.identity(reader) == native.identity(folder/"reader"/native.stock.READER)
        assert len(rows) == 16 and wall_roi["point_count"] == 8
        assert list(arms) == [name for name,_ in native.ARM_TICKS]
        assert all(record["status"] == "pending" for record in arms.values())
        arms["swatches"]["status"] = "passed"
        arms["room-before"]["status"] = "running"
        raise ValueError("fixture capture failure")

    monkeypatch.setattr(native,"prepare_package",prepare)
    monkeypatch.setattr(native,"build_reader",build)
    monkeypatch.setattr(native,"capture_all",capture)
    with pytest.raises(ValueError,match="fixture capture failure"):
        native.main()
    receipt = json.loads((directory/"receipt.json").read_bytes())
    assert receipt["role"] == native.ISOLATED_ROLE != native.ROLE
    assert (receipt["plan"],receipt["source_commit"],receipt["source_tree"]) == (plan["id"],plan["revision"],plan["tree"])
    assert (receipt["workflow_run"],receipt["workflow_attempt"]) == ("19","2")
    assert receipt["status"] == "failed"
    assert [receipt["arms"][label]["status"] for label,_ in native.ARM_TICKS] == ["passed","failed","pending"]
    assert native.identity(directory/"frozen-wall-roi.json")["sha256"] == receipt["wall_roi_sha256"]
    assert receipt["reader"]["retained_inventory"]["reader/"+native.stock.READER] == receipt["reader"]["outputs"][native.stock.READER]


# D3D interfaces are stand-ins. The four functions controlling wait,
# shutdown, and release are compiled from the build-time authoring overlay.
_SHUTDOWN_FIXTURE = r'''
#include <cassert>
#include <cstdint>
#include <cstring>
#include <memory>
#include <string_view>
#include <utility>
#include <vector>

#define _WIN32 1
#define NW_STUDIO_NATIVE_OBSERVATION 1
using HANDLE = void*;
using HRESULT = int;
using DWORD = unsigned long;
constexpr HRESULT S_OK = 0;
constexpr DWORD WAIT_OBJECT_0 = 0, WAIT_TIMEOUT = 258, WAIT_FAILED = 0xffffffff;
constexpr DWORD kFenceTimeoutMs = 5000;
constexpr bool FAILED(HRESULT value) { return value < 0; }
enum class ExitCode { Success, GpuSubmissionFailed, ExecutionFenceTimeout, DeviceRemoved };
struct Resource { void Release() {} };
using ID3D12Resource = Resource;
struct ID3D12Device : Resource {};
struct ID3D12Fence : Resource {
    std::uint64_t completed = 16;
    std::vector<std::uint64_t> registrations;
    std::uint64_t GetCompletedValue() { return completed; }
    HRESULT SetEventOnCompletion(std::uint64_t target, HANDLE) {
        registrations.push_back(target);
        return S_OK;
    }
};
struct StudioFenceTrace {
    std::uint64_t before{};
    HRESULT event_result{};
    DWORD wait_result{}, wait_error{};
    bool read_before{}, registered_event{}, waited{};
};
struct StageResult {
    std::string_view stage;
    std::uint64_t target;
    ExitCode result;
    bool operator==(const StageResult&) const = default;
};
std::vector<StageResult> observed;
std::vector<DWORD> outcomes;
std::size_t calls = 0;
DWORD WaitForSingleObject(HANDLE value, DWORD timeout) {
    assert(timeout == 5000 && calls < outcomes.size());
    const DWORD result = outcomes[calls++];
    if (result == WAIT_OBJECT_0) {
        auto& fence = *static_cast<ID3D12Fence*>(value);
        fence.completed = fence.registrations.back();
    }
    return result;
}
DWORD GetLastError() { return 7; }
void CloseHandle(HANDLE) {}
struct PlatformState {
    struct Frame { std::uint64_t fence_value; Resource *upload{}, *command_list{}, *allocator{}; };
    struct Slot { Resource *upload{}, *resource{}; };
    struct Pipeline { Resource* pipeline_state{}; };
    struct Root { Resource* root_signature{}; };
    struct Window { void Destroy() {} } window;
    struct Profile { int allocation_bytes() const { return 0; } void Reset() {} } stage_profile;
    std::vector<Frame> frames{{17}};
    std::vector<Slot> resources;
    std::vector<Pipeline> pipelines;
    std::vector<Root> root_signatures;
    std::vector<Resource*> backbuffers;
    std::vector<std::pair<Resource*,int>> deferred_readbacks;
    Resource *package_heap{}, *display_texture{}, *display_pipeline{}, *display_root_signature{},
             *timestamp_readback{}, *timestamp_heap{}, *rtv_heap{}, *cbv_srv_uav_heap{}, *sampler_heap{},
             *swapchain{}, *queue{}, *adapter{}, *factory{};
    int display_texture_allocation_bytes{};
    ID3D12Fence* fence{};
    ID3D12Device* device{};
    HANDLE fence_event{};
    bool device_removal_observed = false;
};
class PackagePlayer {
public:
    struct Config { bool observe_native_failure = true; } config_;
    std::unique_ptr<PlatformState> platform_ = std::make_unique<PlatformState>();
    bool initialized_ = true, shutting_down_ = false, minimized_ = false, suspended_ = false;
    int sampled_history_cache_ = 0, shutdown_count_ = 0;
    bool sampled_history_reuse_enabled_ = false;
    ExitCode last_exit_ = ExitCode::Success;
    ExitCode Fail(ExitCode code, const char*, const char*, const char*, const char*, const char*,
                  const char*, const char*) { return last_exit_ = code; }
    bool CheckD3D12Validation(const char*) { return false; }
    void RemoveEngineResourceAllocation(int) {}
    void ReleaseAliasedResourceHeap(Resource*) {}
    ExitCode WaitForAllFrames(const char* stage);
    ExitCode shutdown();
    void ReleasePlatform() noexcept;
};
// @wait@
ExitCode ObserveStudioFenceWait(const char* stage, ID3D12Device*, ID3D12Fence* fence,
                               std::uint64_t target, HANDLE event, DWORD timeout, bool&) {
    StudioFenceTrace trace{};
    const ExitCode result = WaitForFenceValue(fence,target,event,timeout,&trace);
    observed.push_back({stage,target,result});
    return result;
}
// @shutdown@

void exercise(std::uint64_t completed, std::vector<DWORD> schedule, ExitCode expected,
              std::vector<StageResult> records, bool observe = true) {
    ID3D12Fence fence;
    fence.completed = completed;
    ID3D12Device device;
    PackagePlayer player;
    player.platform_->fence = &fence;
    player.platform_->device = &device;
    player.platform_->fence_event = &fence;
    player.config_.observe_native_failure = observe;
    calls = 0;
    outcomes = std::move(schedule);
    observed.clear();
    assert(player.shutdown() == expected && player.shutdown_count_ == 1 && player.platform_ == nullptr);
    assert(calls == outcomes.size() && fence.registrations == std::vector<std::uint64_t>(calls,17));
    assert(observed == records);
}
int main() {
    using enum ExitCode;
    exercise(16,{WAIT_OBJECT_0},Success,{{"shutdown_wait",17,Success}});
    exercise(UINT64_MAX,{},DeviceRemoved,{{"shutdown_wait",17,DeviceRemoved},
                                        {"release_platform_wait",17,DeviceRemoved}});
    exercise(16,{WAIT_TIMEOUT,WAIT_OBJECT_0},ExecutionFenceTimeout,{{"shutdown_wait",17,ExecutionFenceTimeout},
                                                                 {"release_platform_wait",17,Success}});
    exercise(16,{WAIT_OBJECT_0},Success,{},false);
}
'''


def test_generated_shutdown_observes_first_wait_and_only_existing_fallback(tmp_path):
    overlay = tmp_path/"overlay"
    subprocess.run([sys.executable, ROOT/"tools/nw08_authoring_runtime_overlay.py",
                    "--repo-root",ROOT,"--output-dir",overlay],check=True)
    code = (overlay/"package_player.cpp").read_text()

    def function_body(begin, end):
        start = code.index(begin)
        return code[start:code.index(end,start)]

    wait = function_body("ExitCode WaitForFenceValue(",
                         '#if NW_STUDIO_NATIVE_OBSERVATION\n#include "studio/nw_studio_native_observation.h"')
    drain = function_body("ExitCode PackagePlayer::WaitForAllFrames(","bool PackagePlayer::CheckDeviceRemoved(")
    shutdown = function_body("ExitCode PackagePlayer::shutdown()", "std::string PackagePlayer::diagnostics_json()")
    source = tmp_path/"shutdown.cpp"
    source.write_text(_SHUTDOWN_FIXTURE.replace("// @wait@",wait).replace("// @shutdown@",drain+shutdown))
    executable = tmp_path/"shutdown-probe"
    subprocess.run(["c++","-std=c++20","-Wall","-Wextra","-Werror",source,"-o",executable],check=True)
    subprocess.run([executable],check=True)
