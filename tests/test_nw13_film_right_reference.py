"""A fixed source right axis admits a full orbit without a fake cut or roll."""
import json
import math
from pathlib import Path
import shutil
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))
import nw03_compiler as compiler
import nw13_film as film
import nw13_scene as scenes

YAW=.0429999977350235*2*math.pi


def _pose(fraction,yaw):
    # Independent reference: authored mode-2 Euler basis reflected on X.
    phase=fraction*2*math.pi
    sx,cx=math.sin(phase),math.cos(phase)
    sy,cy=math.sin(yaw),math.cos(yaw)
    forward=(-cx*sy,-sx,cx*cy)
    up=(-sx*sy,cx,sx*cy)
    right=(-cy,0.,-sy)
    target=(-7*fraction,0.,0.)
    position=tuple(t-(5-2*fraction)*k for t,k in zip(target,forward,strict=True))
    return position,target,forward,up,right


def graph(tmp_path,*,mode="right",axis=None,yaw=YAW,exact_name="orbit"):
    f=ROOT/"productions/nw20/c_pre_ab"
    geometry,scene,prod=[json.loads(f.with_suffix("."+s+".json").read_bytes()) for s in ("geometry","scene","production")]
    prod["rendering"].update(width=65,height=37)
    scene["cameras"]=[scene["cameras"][0]]
    shot=scene["cameras"][0]["shots"][0]
    duration=shot["end_tick"]
    ticks=[duration*i//32 for i in range(33)]
    poses=[_pose(t/duration,yaw) for t in ticks]
    shot.update(position=poses[0][0],target=poses[0][1],up=poses[0][4] if axis is None else axis)
    for i,name in enumerate(("position_track","target_track")):
        shot[name]={"channel":"transform.position","value_type":"vec3","keys":[
            {"tick":t,"value":p[i],"interpolation":"linear"} for t,p in zip(ticks,poses,strict=True)]}
    if mode is not None:
        prod["analytic_surfaces"]["camera_reference"]=mode
    path=tmp_path/(exact_name+".nwgraph")
    path.write_text(film.import_graph(geometry,scene,prod,source_name=path.name),encoding="utf-8",newline="\n")
    return path,compiler.load_graph(path),ticks


def test_source_orbit_remains_right_referenced_in_real_cpu_and_emitted_camera(tmp_path):
    p,g,ticks=graph(tmp_path)
    root=g.nodes["film"]
    oracle=film.FrameOracle(g,root)
    for t in ticks:
        state=scenes.camera_state(oracle.scene,t,action_tick=0.)
        eye,target,front,up,_=_pose(t/ticks[-1],YAW)
        assert state.position==pytest.approx(eye)
        assert state.target==pytest.approx(target)
        assert state.forward==pytest.approx(front)
        assert state.up==pytest.approx(up)
    assert oracle.sample(ticks[8],(31,17,34,20))[0][3::4]==[1.]*9
    emitted=film.emit(g,root,entry_point="CSMain")
    opt="c.up=normalize(cross(c.up,normalize(c.target-c.eye)));"
    assert emitted.count(opt)==1 and emitted.index(opt)<emitted.index("void FilmPrepare")
    _,disabled,_=graph(tmp_path,mode=None,exact_name="default")
    off=film.FrameOracle(disabled,disabled.nodes["film"])
    assert scenes.camera_state(off.scene,ticks[8]).up!=pytest.approx(_pose(ticks[8]/ticks[-1],YAW)[3])
    assert opt not in film.emit(disabled,disabled.nodes["film"],entry_point="CSMain")
    _,_,onwork=film.admit_film(g,root)
    _,_,offwork=film.admit_film(disabled,disabled.nodes["film"])
    assert onwork["work_units"]==offwork["work_units"]+32
    if (dxc:=shutil.which("dxc")):
        nwp=tmp_path/"camera.nwp"
        compiler.compile_package(p,nwp,document=g,dxc_executable=dxc,allow_unpinned_dxc=True)
        assert nwp.stat().st_size>0
        assert film.compile_inline_ray_payload(g,tmp_path/"inline",Path(dxc),allow_unpinned_dxc=True)["inline_shader_bytes"]>0


def test_camera_reference_fails_closed_for_wrong_kind_axis_or_parallel_support(tmp_path):
    for mode,axis,yaw,reason in (
        ("up",None,YAW,"camera_reference must be right"),
        ("right",[2,0,0],YAW,"right must be a unit direction"),
        ("right",[0,0,1],0.,"camera"),
    ):
        _,g,_=graph(tmp_path,mode=mode,axis=axis,yaw=yaw)
        with pytest.raises(ValueError,match=reason):
            film.admit_film(g,g.nodes["film"])


def test_authored_c_pre_d_retains_source_matrix_bounds_and_action_field(tmp_path):
    import film_surfaces as surfaces
    s=ROOT/"productions/nw20/c_pre_d"
    g,scene,prod=[json.loads(s.with_suffix("."+n+".json").read_bytes()) for n in ("geometry","scene","production")]
    path=tmp_path/"real-c-pre-d.nwgraph"
    path.write_text(film.import_graph(g,scene,prod,source_name=prod["graph"]),encoding="utf-8",newline="\n")
    doc=compiler.load_graph(path);root=doc.nodes["film"]
    _,dispatch,work=film.admit_film(doc,root)
    assert dispatch.extent==(1920,1080)
    assert work["analytic_partition_records"]==2990
    # Includes the bounded SRV directory lookup without changing the cap.
    assert work["work_units"]==4120640<work["work_limit"]==4194304
    assert work["depth_of_field_depth_samples"]==130560
    oracle=film.FrameOracle(doc,root)
    config=oracle.scene.film_surfaces
    assert config["screen"]["order"]==("bloom","ao","dof")
    # Independent pinned-reference clock/eye and field checks, both directions
    # through the interval. Geometry action and presentation pose remain distinct.
    duration=658287
    source_u=lambda t:min(1,max(0,((2633149+t)*152917/(65536*48000)-128)/32))
    for t in (0,duration//4,duration//2,3*duration//4,duration-1):
        u=source_u(t)
        expected=_pose(u,YAW)
        current=scenes.camera_state(oracle.scene,t,action_tick=duration-1-t)
        assert current.position==pytest.approx(expected[0],abs=.0004)
        assert current.forward==pytest.approx(expected[2],abs=1.7e-5)
        assert current.up==pytest.approx(expected[3],abs=1.7e-5)
        first,last=config["field"]["time_range"]
        action_x=-5-4*(first+(last-first)*(t/duration))
        # The non-presented endpoint clamps to 1; keep this stated small
        # interpolation difference distinct from an implementation error.
        assert action_x==pytest.approx(-5-4*u,abs=4e-6)
        assert surfaces.field_value(config,t,(action_x,0.,0.)) is None
        assert math.isfinite(surfaces.field_value(config,t,(action_x+.01,0.,0.)))
    assert math.isfinite(surfaces.field_value(config,duration-1,(-5,0.,0.)))
    hlsl=film.emit(doc,root,entry_point="CSMain")
    assert "center.x+=-4.0*localTime;" in hlsl
    assert "void FilmSurfaceDofDepth" in hlsl


def test_reflected_partition_preserves_source_hits_winding_and_seams():
    import base64
    import hashlib
    import film_surfaces as surface
    s=ROOT/"productions/nw20/c_pre_d"
    g,scene,prod=[json.loads(s.with_suffix("."+n+".json").read_bytes())for n in ("geometry","scene","production")]
    raw=prod["analytic_surfaces"]["partition"]
    assert raw["reflection"]=="x"
    assert hashlib.sha256(base64.b64decode(raw["planes_le"])).hexdigest()==(
        "dff2a14e370a55c725505f2b729656bb02a35950cfa556c21299279de13384fa")
    doc,errors=compiler.parse_graph_text(film.import_graph(g,scene,prod,source_name=prod["graph"]))
    assert doc and not errors
    root=doc.nodes["film"]
    cfg=film.FrameOracle(doc,root).scene.film_surfaces
    si=cfg["objects"]["splitter"]|{"masked":False}
    scale=9.34000015258789
    reflect=lambda a:(-a[0],a[1],a[2])
    expected=(
        ((.2,-.4,.7),(1,.15,.4),.0626443345063255,(-.399008184671402,.7959689497947693,-.4552208185195923)),
        ((-.25,1.1,2.1),(-.65,-.3,1),.1192452404137431,(.06211337819695473,-.3324635326862335,-.9410685300827026)),
        ((0,0,0),(1,0,0),0.,(-1,0,0)),
        ((1.1,2.2,-.9),(.334,.66,.032),.2943100836612366,(-.8712708353996277,-.004137326497584581,-.4907852113246918)),
        ((-18,0,0),(1,0,0),8.65999984741211,(-1,0,0)),
        ((0,-18,-18),(0,1,1),8.65999984741211,(0,-1,0)),
    )
    different=0
    for eye,ray,distance,normal in expected:
        eye,ray=reflect(eye),reflect(ray)
        local,r=tuple(x/scale for x in eye),tuple(x/scale for x in ray)
        hit=surface.intersect(cfg,si,0,local,r,eye,ray,0,40)
        assert hit[0]==pytest.approx(distance,abs=2e-12)
        assert hit[1]==pytest.approx(tuple(x+distance*y for x,y in zip(local,r,strict=True)),abs=2e-12)
        assert hit[2]==pytest.approx(reflect(normal),abs=2e-9)
        assert sum(a*b for a,b in zip(hit[2],r,strict=True))<0
        old=surface.intersect(cfg|{"partition_reflect_x":False},si,0,local,r,eye,ray,0,40)
        different+=old is None or abs(old[0]-distance)>1e-8
    assert different>=2
    source=film.emit(doc,root,entry_point="CSMain")
    assert "float3(-localOrigin.x,localOrigin.yz)" in source
    assert "float3(-localRay.x,localRay.yz)" in source
    assert "normal.x=-normal.x;" in source
