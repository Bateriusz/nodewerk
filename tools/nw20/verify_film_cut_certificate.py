"""Explicit local source-cut checks; intentionally outside default pytest discovery.

Run from the repository root: python tools/nw20/verify_film_cut_certificate.py
This is source evidence only: no export, shader build, or hardware.
"""
import hashlib
import math
import sys
from pathlib import Path

import unittest

checks = unittest.TestCase()

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(TOOLS))

from nw20 import film_cut_certificate as cert
from nw20 import film_cut_sunset as sunset


def test_exact_source_clock_and_half_open_cut():
    rows = ((6815939,81788923),(6815940,81788928),
            (7043626,82804731),(7043627,82804736),
            (7050971,82837499),(7050972,82837504),(7050973,82837508),
            (7058316,82870267),(7058317,82870272),
            (7756068,85983227),(7756069,85983232))
    assert [(t,cert.source_q16(t)) for t,_ in rows] == list(rows)
    assert cert.phase(7050972) == .25
    assert cert.phase(7043627) == 31/128
    assert cert.phase(7058316) < 33/128
    assert cert.phase(7050972) == .25  # a re-entry is the same pure clock call
    for value in (7043626,7058317,7043627.0,True):
        with checks.assertRaisesRegex(ValueError,"half-open"):
            cert.phase(value)
    with checks.assertRaisesRegex(ValueError,"u32"):
        cert.source_q16(0xffffffff)


def test_release_rounding_cell_normal_zero_wrong_words_and_ties():
    assert cert.release_word(0) == 0
    assert cert.release_cell(0,0) == -.5
    with checks.assertRaisesRegex(ValueError,"canonical zero"):
        cert.release_cell(0,cert.fword(1.))
    for value in (2**-12,110.33180236816406,4096.,57686.546875,65536.):
        q = cert.fword(value)
        x = cert.release_word(q)
        # Independent mathematical witness; most importantly neither adjacent
        # normalized encoding may substitute for this authored result.
        assert cert.release_cell(q,x) == cert.f32(-cert.f32(.125*value**.375)-.5)
        for word in (x-1,x+1):
            with checks.assertRaisesRegex(ValueError,"nearest-even"):
                cert.release_cell(q,word)
    for word in (1,0x80000000,0x7f800000,0x7fc00000):
        with checks.assertRaises(ValueError):
            cert.release_word(word)
    a,mid,b = cert.Dyad(6,0),cert.Dyad(7,0),cert.Dyad(8,0)
    assert cert.in_cell(mid,a,mid,2) and cert.in_cell(mid,mid,b,4)
    assert not cert.in_cell(mid,a,mid,1) and not cert.in_cell(mid,mid,b,3)
    with checks.assertRaisesRegex(ValueError,"256-bit"):
        cert.mul(1<<200,1<<100)


def test_all_63_closed_boundaries_charge_both_and_adjacent_strips():
    for edge in range(1,cert.STRIPS):
        z = 14*edge/cert.STRIPS
        e = cert.Envelope((0.,5.,z),(0.,5.,z))
        result = cert.charge((e,),(e,))
        assert tuple(i for i,v in enumerate(result.histogram) if v) == tuple(
            range(max(0,edge-2),min(cert.STRIPS,edge+2)))
    a = cert.Envelope((0.,-1.,-.01),(0.,-.1,.01))
    b = cert.Envelope((0.,.1,.01),(0.,1.,.02))
    assert cert.charge((a,),(a,)).behind == 1
    joined = cert.charge((a,),(b,))
    assert joined.horizons == 1 and set(joined.histogram) == {1}
    with checks.assertRaisesRegex(ValueError,"finite"):
        bad = cert.Envelope((0.,math.nan,0.),(0.,1.,1.))
        cert.charge((bad,),(a,))
    with checks.assertRaisesRegex(ValueError,"precharge"):
        cert.charge((a,)*(cert.RANK_LIMIT+1),(b,)*(cert.RANK_LIMIT+1))
    with checks.assertRaisesRegex(ValueError,"precharge"):
        cert.charge((a,),(b,),strips=65)
    left = cert.charge((a,),(b,)).remaining
    assert cert.charge((a,),(b,),extra=left).remaining == 0
    assert cert.charge((a,),(b,),extra=left+1).remaining == -1


def test_canonical_capsule_rejects_bad_size_clock_and_camera():
    raw = sunset.canonical_capsule()
    assert len(raw) == sunset.SIZE == 352
    assert hashlib.sha256(raw).hexdigest() == sunset.HASH
    for bad in (raw[:-1],raw+b"x",
                raw[:20]+bytes([raw[20]^1])+raw[21:],
                raw[:-1]+bytes([raw[-1]^1])):
        with checks.assertRaisesRegex(ValueError,"unrecognized"):
            sunset.run(bad)


def test_source_envelopes_and_moving_frozen_control():
    r = sunset.run(sunset.canonical_capsule())
    g = r.charge
    assert len(g.histogram) == 64 and max(g.histogram) == 608
    assert (g.horizons,g.behind,g.modeled,g.remaining) == (128,512,4114961,79343)
    assert r.immutable_input == 352 and r.logical_interval_scratch == 405764
    for control,maximum,work,remaining in (
        (r.forty_eight_strip_control,669,4364817,-170513),
        (r.two_unit_reserve_control,643,4258321,-64017),
    ):
        assert max(control.histogram) == maximum
        assert (control.modeled,control.remaining) == (work,remaining)
        assert control.remaining < 0
    assert .83317 < r.max_elapsed < .83318
    assert r.cone[0] > .373120 and r.cone[1] > .0412707 and r.cone[2] < -.0278399
    assert math.isclose(r.reach,192.10719831077,rel_tol=0,abs_tol=1e-10)
    moving,runner = r.moving
    frozen, = r.frozen
    assert (moving[1:4],runner[1:4],frozen[1:4]) == (
        (4056,2712,5),(4059,2715,4),(4061,2717,3))
    assert math.isclose(moving[0],4.576794147,rel_tol=0,abs_tol=2e-6)
    assert math.isclose(frozen[0],4.702711582,rel_tol=0,abs_tol=2e-6)
    assert all(math.isclose(a,b,rel_tol=0,abs_tol=2e-6) for a,b in zip(moving[4:],(.375,.009886192),strict=True))
    assert all(math.isclose(a,b,rel_tol=0,abs_tol=2e-6) for a,b in zip(frozen[4:],(.465924531,.009615556),strict=True))


def test_opposite_reflection_must_not_qualify_the_source_hit():
    with checks.assertRaisesRegex(sunset.ControlError,"winding"):
        sunset.run(sunset.canonical_capsule(),reflected=False)


def test_endpoint_and_union_cost():
    def xyz(words):
        return tuple(cert.fvalue(int(x,16)) for x in words.split())

    def point(v):
        return cert.Envelope(v,v)

    # Rank 1300 at tick 7050972. Exact division would wrongly exclude it.
    eye = point(xyz("bed899ab 3d892f00 bfb6751d"))
    ray = point(xyz("bf2fab3f 3ee026b3 3f14b679"))
    box = cert.Envelope(xyz("c06efcdd 400b7c62 3fab22a9"),
                        xyz("c05dd96b 40186b4a 3fdbe0f4"))
    assert not cert.slab_excluded(box,eye,ray)
    origin = point((0.,0.,0.))
    miss = cert.Envelope((1.,4.,1.),(2.,5.,2.))
    assert cert.slab_excluded(miss,origin,point((1.,1.,1.)))
    assert cert.slab_excluded(miss,origin,point((-1.,-1.,-1.)))
    for z in (0.,-0.,2**-140,math.nan,math.inf):
        assert not cert.slab_excluded(miss,origin,point((1.,1.,z)))
    assert not cert.slab_excluded(miss,origin,cert.Envelope((1.,1.,-1.),(1.,1.,1.)))
    for h in (True,-1,64):
        with checks.assertRaises(ValueError):
            cert.charge((box,),(box,),halo=h)
    result = sunset.run(sunset.canonical_capsule(),halo=1).charge
    assert (max(result.histogram),result.remaining) == (727,-408081)


if __name__ == "__main__":
    import time
    source_checks = (
        test_endpoint_and_union_cost,
        test_exact_source_clock_and_half_open_cut,
        test_release_rounding_cell_normal_zero_wrong_words_and_ties,
        test_all_63_closed_boundaries_charge_both_and_adjacent_strips,
        test_canonical_capsule_rejects_bad_size_clock_and_camera,
        test_source_envelopes_and_moving_frozen_control,
        test_opposite_reflection_must_not_qualify_the_source_hit,
    )
    started = time.monotonic()
    for check in source_checks:
        check()
        print(f"PASS {check.__name__}",flush=True)
    print(f"{len(source_checks)} explicit source-cut checks passed ({time.monotonic()-started:.2f} s)")

