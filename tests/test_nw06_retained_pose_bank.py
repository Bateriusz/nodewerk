"""Frame pose bank owns source phase and ordinary relocation."""
import pytest

import nw06_retained_pose_bank as pose


def controls(cycles=32):
    def lane(first,last):
        return [[0,first],[1,last]]

    flat=lane(0,0)
    identity=[1,1,1,0,0,0,0,0,0]
    return dict(clock=dict(numerator=1,denominator=1,remainder=0,offset=0,span=32),
                position=dict(x=flat,y=flat,z=flat),rotation_turns=dict(x=flat,y=flat,z=flat),
                position_term=dict(axes=dict(x=flat,y=lane(1,2),z=flat),gain=.125,cycles=cycles),
                models=[dict(parent=identity,parent_gain=[0,0,0],step=[1,1,1,0,0,0,1,0,0],
                             step_gain=[0,0,0],count=2,inner=identity,translation_term=None)])


def test_frame_pose_owns_camera_and_cumulative_model_prefix():
    bank=pose.read(controls(),32)
    camera, first, second = pose.evaluate(bank,7)
    assert camera.translation== (0., .125, 0.)
    assert first.translation==(0.,0.,0.) and second.translation==(1.,0.,0.)
    raw=pose.payload(bank,10,15)
    assert pose.decode(raw)==(10,15,bank)
    assert pose.decode(pose.relocate(raw,{10:12,15:18}))==(12,18,bank)
    assert "wrapped=RetainedScalarFTZ(scaled-floor(scaled))" in pose.shader(bank)


def test_unsupported_pose_phase_is_rejected():
    with pytest.raises(ValueError,match="cycles"):
        pose.read(controls(33),32)

    source=controls()
    model=source["models"][0]
    model.update(step=[.125,.125,.125,0,0,0,0,0,0],count=6)
    safe=pose.read(source,32)
    assert tuple(pose.evaluate(safe,0))[-1].rows[0][0]==2**-15
    for count in (7,12):
        model["count"]=count
        with pytest.raises(ValueError,match="frame pose normal conditioning"):
            pose.read(source,32)
    # 1/64 clears the absolute floor but cannot supply the condition ratio.
    model.update(step=[.125,1,1,0,0,0,0,0,0],count=3)
    with pytest.raises(ValueError,match="frame pose normal conditioning"):
        pose.read(source,32)
    # The active inner is applied once to each row, never accumulated.
    model.update(step=list(pose.IDENTITY_SRT),inner=[.125,1,1,0,0,0,0,0,0],
                 translation_term=dict(cycles=1,phase_add=0,gain=1))
    assert pose.read(source,32).rows==4
    model["parent"]=[.125,1,1,0,0,0,0,0,0]
    with pytest.raises(ValueError,match="frame pose normal conditioning"):
        pose.read(source,32)


def test_grid_term_preserves_rounding_order_and_owned_tracks():
    source=controls()
    model=source["models"][0]
    source["position_term"]["axes"]["y"]=[[0,-4],[1,4]]
    model["parent"]=[1,1,1,0,0,.25,0,0,0]
    model["inner"]=[1,1,1,0,0,0,1,0,0]
    model["translation_term"]=dict(cycles=16,phase_add=0.5000000596046448,gain=2)
    result=pose.read(source,32)
    raw=pose.payload(result,10,15)
    assert pose.decode(raw)==(10,15,result)
    _,first,second=pose.evaluate(result,0)
    assert first.translation[0]<0.0 and first.translation[1]==1.0
    assert second.translation[0]==first.translation[0] and second.translation[1]==2.0
    model["translation_term"]["phase_add"]=.5
    donor=tuple(pose.evaluate(pose.read(source,32),0))
    assert donor[1].translation[0]==0.0
    assert pose.shader(result).index("Then(inner,Then(translation,stack))")>0
    source["position_term"]=None
    with pytest.raises(ValueError,match="owned repeated XYZ"):
        pose.read(source,32)


@pytest.mark.parametrize("count,groups,error", [(4,9,"group capacity"),(5,7,"row capacity")])
def test_pose_group_and_matrix_row_limits_are_distinct(count,groups,error):
    source=controls()
    model=dict(source["models"][0],count=count)
    source["models"]=[model]*groups
    with pytest.raises(ValueError,match=error):
        pose.read(source,32)
