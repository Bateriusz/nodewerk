"""Component tests of the new source emitter, not a native precision proof."""
from pathlib import Path
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import film_projected_surface as ps
import film_projected_surface_hlsl as hlsl


def fields():
    n={"coordinates":"camera_normal","axes":[[1,0,0],[0,1,0]],
       "phase":[.5,.5],"pattern":"pulse_rect","color":[1,0,0],"opacity":1}
    p=dict(n,coordinates="camera_position",color=[0,1,0]);p.pop("phase")
    p["phase_track"]={"interpolation":"linear","keys":[{"tick":2,"value":[-.5,0]},
        {"tick":10,"value":[.5,0]},{"tick":11,"value":[.75,0]}]}
    return ps.parse({"version":1,"materials":{"m":{"layers":[n,p]},"z":{"layers":[n]}}},16,["m","z"])


def test_source_uses_actual_material_slots_and_independent_phases():
    m=fields();s=hlsl.shader_source(m,["unused","m","other","z"])
    assert "if(index<3u)" in s and "if(index==1u)" in s and "if(index==3u)" in s
    assert "if(index==0u)" not in s
    assert "nwPSPhase1_0" in s and "nwPSPhase1_1" in s
    assert "float(t-2u)/float(8u)" in s and "float(t-10u)" not in s
    assert "asfloat(0xbf000000u)" in s and "asfloat(0x3f000000u)" in s
    assert "precise float3 delta=hit-eye;" in s and "precise float3 scaled=ng/size;" in s
    assert "all(isfinite(ng))" in s and "frac(q)" in s
    assert "register(" not in s and "cameraAt(" not in s
    with pytest.raises(ValueError,match="slot order"):
        hlsl.shader_source(m,["m"])


def test_exact_hook_supplies_resolved_basis_without_geometry_or_normal_edit():
    stock=hlsl._DIRECT+"\n"+hlsl._BASE+"0;\nreturn color;\n}\n"
    stock+="void sceneSample(){color="+hlsl._CALL+";hit=nextHit;color="+hlsl._CALL+";}"
    m=fields();s=hlsl.specialize(stock,m,["m","z"])
    assert "uint stateBase,float3 eye,float3 right,float3 up,float3 forward) {" in s
    assert s.count("stateBase,cam.eye,right,up,forward)")==2
    assert s.count("asuint(hit.position.x),asuint(hit.position.y),asuint(hit.position.z),"
                   "asuint(hit.normal.x),asuint(hit.normal.y),asuint(hit.normal.z),t,m.base.x,m.base.y,m.base.z)")==1
    assert "REFLECTIONS || FILM_CAPTURE_DEPTH" in s
    assert hlsl.specialize(stock,{},[])==stock
    for wrong in (s,stock.replace(hlsl._CALL,"wrong"),stock+stock):
        with pytest.raises(ValueError,match="unrecognized"):
            hlsl.specialize(wrong,m,["m","z"])
