"""Finite image-program wire and staged recurrence regression."""
import struct

import pytest

import nw06_retained_image_program as image


def recipe(count, fade):
    return dict(width=16, height=16, base_rgba8=[9, 5, 1, 255],
                glows=[dict(center=[.5, .5], radius=[0, .1], half_size=[.01, .1],
                            rgba8=[40, 100, 160, 255], alpha=1, power=0, wrap=0)],
                transform_mul=dict(affine=[.4, 1., 1., .5, .5, 3], count=count,
                                    tint_rgba8=[255]*4, fade_rgba8=fade),
                final_affine=None)


def test_image_program_roundtrip_preserves_each_cumulative_fade():
    controls = image.read(recipe(4, [240, 240, 240, 255]))
    wire = image.payload(controls, 10, 4)
    assert image.decode(wire) == (10, 4, controls)
    assert list(image.schedule(controls))[2:10] == [("fade", 6, 6), ("add_copy", 6, 7)]*4
    stages = list(image.stages(controls))
    fades = [stage for stage in stages if stage.entry=="RetainedImageProgramFadeCS"]
    assert len(fades) == 4 and len({stage.source for stage in fades}) == 1
    assert len(stages) == len(list(image.schedule(controls)))
    assert all(stage.slots == (6, 7, 8) for stage in stages)


def test_image_program_uses_tint_once_and_rejects_foreign_header_bits():
    from fractions import Fraction

    controls = image.read(recipe(2, [255]*4))
    assert [row[0] for row in image.schedule(controls)][1:4] == ["seed", "add_copy", "add_copy"]
    bad = bytearray(image.payload(controls, 10, 0))
    struct.pack_into("<I", bad, 44, 1)
    with pytest.raises(ValueError, match="header|controls"):
        image.decode(bytes(bad))

    # Exact midpoint powers around an even and an odd lower endpoint.
    # Include the longest legal recurrence and both closed input endpoints.
    for lower in (0x3f800000,0x3f800001):
        a,b=image._floats((lower,lower+1))
        midpoint=(Fraction(a)+Fraction(b))/2
        boundary=midpoint**67
        step=Fraction(1,boundary.denominator)
        assert image._root_f32(boundary-step,67)==a
        assert image._root_f32(boundary,67)==(b if lower&1 else a)
        assert image._root_f32(boundary+step,67)==b
    assert image._root_f32(.25,1)==.25 and image._root_f32(2.,1)==2.
    source=recipe(2,[255]*4)
    repeat=source["transform_mul"]
    repeat["affine"][1]=.25
    assert [row[1] for row in image.repeat_affines(image.Repeat(tuple(repeat["affine"]),2,0,0))]==[.5,0.]
    with pytest.raises(ValueError,match="copy scale becomes singular"):
        image.read(source)
    # The direct transform has no repeated delta.
    assert image.read(dict(source,transform_mul=None,final_affine=repeat["affine"])).final_affine[1]==.25
    repeat["affine"][1]=-.25
    repeat["count"]=3
    negative=image.read(source)
    assert all(row[1]<=-.25 for row in image.repeat_affines(negative.repeat))
    assert image.decode(image.payload(negative,10,0))==(10,0,negative)


@pytest.mark.parametrize("count", (0, 68))
def test_image_program_rejects_out_of_domain_recurrence(count):
    with pytest.raises(ValueError, match="repeat count"):
        image.read(recipe(count, [240, 240, 240, 255]))
