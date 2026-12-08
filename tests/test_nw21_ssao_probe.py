import math
from pathlib import Path
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import film_surface_screen as screen
import nw21_ssao_probe as probe


def test_orientation_uses_same_bank_without_the_authored_grid():
    legacy=[screen._orientation(x,71,4/3,"baseline") for x in range(64)]
    independent=[screen._orientation(x,71,4/3,"orientation") for x in range(64)]
    assert legacy[:48]==legacy[16:]
    assert independent[:48]!=independent[16:]
    assert set(independent)==set(range(16))
    # Pin uint32 low bits against an independent shader-style calculation.
    assert [screen._orientation(x,y,4/3,"orientation") for x,y in
            ((0,0),(1,0),(119,152),(1179,1052),(2559,1439))]==[0,2,7,12,15]


def test_fractional_taps_are_exact_bilinear_scatter_not_rounded_placements():
    scale=4/3
    old=screen._ao_taps(scale,"baseline")
    new=screen._ao_taps(scale,"taps")
    assert set(x for x,_,_ in old)=={-4,-3,-1,0,1,3,4}
    assert set(x for x,_,_ in new)==set(range(-4,5))
    assert len(new)==77
    assert sum(k for _,_,k in new)==pytest.approx(sum(k for _,_,k in old))
    table={(x,y):k for x,y,k in new}
    for (x,y),k in table.items():
        assert k==pytest.approx(table[-x,y])==pytest.approx(table[y,x])
    normal=lambda x,y:(0,0,1)
    sample=lambda x,y: .5 + .18*math.sin(0.7*x)*math.cos(0.3*y)
    # Independent interpolation before accumulation: same continuous
    # sampling locations, checked at a clamped corner and at interior.
    for origin in ((0,0),(11,19)):
        explicit=weight=0
        ox,oy=origin
        for dy in range(-3,4):
            for dx in range(-3,4):
                qx,qy=ox+dx*scale,oy+dy*scale
                bx,by=math.floor(qx),math.floor(qy)
                u,v=qx-bx,qy-by
                k=max(0,4-math.hypot(dx,dy))
                vlerp=sum(sample(max(0,bx+i),max(0,by+j))*(u if i else 1-u)*(v if j else 1-v)
                          for i in range(2) for j in range(2))
                explicit+=k*vlerp
                weight+=k
        assert screen._ao_filter(*origin,(32,32),.853,new,sample,normal)==pytest.approx(explicit/weight)
    for integer_scale in (1,2):
        assert screen._ao_taps(integer_scale,"taps")==screen._ao_taps(integer_scale,"baseline")


def test_fractional_filter_checks_normals_before_blending_and_retains_occlusion():
    taps=screen._ao_taps(4/3,"taps")
    def normal(x,y):return (0,0,1) if x<16 else (1,0,0)
    def ao(x,y):return .5 if x<16 else 1.
    assert screen._ao_filter(15,13,(32,32),.853,taps,ao,normal)==pytest.approx(.5)
    assert screen._ao_filter(16,13,(32,32),.853,taps,ao,normal)==pytest.approx(1.)
    # A same-surface occlusion dip must still affect two rows beside it,
    # with a bounded normalized response below the unoccluded value.
    for x in (10,12):
        weight=screen._ao_filter(x,13,(32,32),.853,taps,
                                 lambda i,j: .3 if i==11 else 1.,normal)
        assert .3<weight<1.


def test_probe_changes_do_not_bleed_into_other_shader_stages():
    root=Path(__file__).resolve().parents[1]
    source=(root/"shaders/nw13/film_surface_screen.hlsl").read_text()
    source="#define ANALYTIC_SURFACE_SCREEN 1\n"+source
    assert screen.ao_probe_source(source,1,"baseline")==source
    assert screen.ao_probe_source(source,1,"taps")==source
    assert screen.ao_probe_source(source,2,"taps")==source
    orient=screen.ao_probe_source(source,1,"orientation")
    anchor="void FilmSurfaceAOFilter"
    assert orient.split(anchor)[1]==source.split(anchor)[1]
    assert "0x846ca68bu" in orient
    bypass=screen.ao_probe_source(source,1,"bypass")
    assert bypass.replace("#define SURFACE_AO_DISABLED 1\n","")==source
    with pytest.raises(ValueError,match="enabled authored"):
        screen.ao_probe_source(bypass,1,"orientation")
    with pytest.raises(ValueError,match="unrecognized"):
        screen.ao_probe_source(source,4/3,"not-supported")


@pytest.mark.parametrize("profile,extent",probe.whole.RENDER_PROFILES.items())
def test_crop_stays_native_and_measures_phase_locked_signal(profile,extent):
    for _name,*window in probe.WINDOWS:
        rect=probe._rect(extent,*window)
        x,y,w,h=rect
        cycles={"1080p":1/4,"1440p":3/16,"2160p":1/8}[profile]
        pattern=bytes(v for yy in range(y,y+h) for xx in range(x,x+w)
                      for v in [round(128+30*math.cos(math.tau*xx*cycles))]*3)
        sx,sy=probe._periodic(pattern,rect,profile)
        assert sx>.01 and sy<1e-10
        assert probe._periodic(bytes([80])*len(pattern),rect,profile)==[0,0]


def test_native_ppm_is_byte_exact_and_rejects_mismatched_metadata(tmp_path):
    p=tmp_path/"capture.ppm"
    raw=bytes(range(24))
    p.write_bytes(b"P6\n4 2\n255\n"+raw)
    assert probe._ppm(p,(4,2))==raw
    assert probe._crop(raw,4,(1,0,1,2))==raw[3:6]+raw[15:18]
    with pytest.raises(ValueError,match="invalid native PPM"):
        probe._ppm(p,(2,4))
    p.write_bytes(b"P6\n4 2\n255\n"+raw[:-1])
    with pytest.raises(ValueError,match="invalid native PPM"):
        probe._ppm(p,(4,2))
