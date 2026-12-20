"""Small neutral structural controls for the assembly6 host producer."""
import pytest

import nw06_retained_procedural as procedural


def source(kind, primitive, steps=None):
    return dict(version=6,material=1,source_pass=0,
                parts=[dict(kind=kind,primitive=primitive,steps=steps or [])])


def test_three_sector_caps_keep_two_triangular_faces():
    assembly = procedural.read(source("capped_cylinder",dict(segments=3,bottom_origin=True)))
    seed,_=procedural.prepare_part(assembly.parts[0])
    assert len(seed.points)==6 and [len(f.corners) for f in seed.faces]==[4,4,4,3,3]
    assert procedural.verify(assembly)==8


def test_torus_wrap_closes_the_final_major_ring():
    assembly = procedural.read(source("closed_torus",dict(major=6,minor=4,outer=.5,inner=.125,phase=.5),
                                     [dict(op="crease_angle",angle=.9)]))
    seed,_=procedural.prepare_part(assembly.parts[0])
    assert seed.faces[-1].corners == (23,3,0,20)
    assert procedural.verify(assembly)==48

    def torus(major, minor):
        return source("closed_torus", dict(major=major, minor=minor, outer=.5, inner=.125, phase=.5))

    # An independent product check covers the entire finite domain and every
    # immediately over-limit minor value without generating all topologies.
    admitted = set()
    for major in range(3, 65):
        for minor in range(3, 343):
            if major * minor <= 1024:
                checked = procedural.read(torus(major, minor))
                assert checked.triangles == 2 * major * minor
                admitted.add((major, minor))
            else:
                with pytest.raises(ValueError, match="torus minor"):
                    procedural.read(torus(major, minor))
    assert len(admitted) == 3169
    assert sum(minor <= 16 for major, minor in admitted) == 868

    for major, minor in ((24, 37), (37, 24), (24, 42), (25, 40), (32, 32),
                         (3, 341), (4, 256), (64, 16)):
        checked = procedural.read(torus(major, minor))
        seed, _ = procedural.prepare_part(checked.parts[0])
        assert len(seed.points) == len(seed.faces) == major * minor
        assert seed.faces[-1].corners == (major * minor - 1, minor - 1, 0, (major - 1) * minor)
        assert procedural.verify(checked) == 2 * major * minor

    for major, minor, field in ((0, 3, "major"), (2, 3, "major"), (65, 3, "major"),
                                (0xffffffff, 3, "major"), (24, 0, "minor"),
                                (24, 2, "minor"), (24, 0xffffffff, "minor")):
        with pytest.raises(ValueError, match="torus " + field):
            procedural.read(torus(major, minor))


def test_repeat_preserves_vertex_count_before_geometry_expansion():
    steps=[dict(op="repeat_srt",srt=[1,1,1,0,0,0,1,0,0],count=2)]
    assembly = procedural.read(source("unit_box",dict(flags=11),steps))
    assert assembly.triangles==24 and assembly.placements==2
    assert procedural.verify(assembly)==24
    steps *= 8
    for step in steps:
        step["count"]=32
    with pytest.raises(ValueError,match="prospective primitive work"):
        procedural.read(source("unit_box",dict(flags=11),steps))


def test_procedural_wire_authenticates_order_counts_and_relocates_owner():
    import struct
    import nwp_retained_procedural as wire

    assembly = procedural.read(source("capped_cylinder",dict(segments=3,bottom_origin=True)))
    data = wire.payload(assembly,10,2)
    assert wire.decode(data)==(10,2,assembly)
    assert wire.decode(wire.relocate(data,{10:88}))==(88,2,assembly)
    invalid = bytearray(data)
    struct.pack_into("<I",invalid,28,12)
    with pytest.raises(ValueError,match="derived fields"):
        wire.decode(bytes(invalid))


def test_synthetic_seed_generates_indexed_init_and_stencil_roles():
    from nw06_retained_procedural_shaders import geometry, outward
    import nwp_retained_outward as wire

    assembly = procedural.read(source("capped_cylinder",dict(segments=3,bottom_origin=True)))
    body=geometry(assembly)
    assert "RetainedV12ProceduralGeometryCS" in body
    assert "Part0Corner[24]" in body and "GeometryRecipe[3u]" in body

    assembly=procedural.read(source("subdivided_box",dict(levels=1,orientation="outward"),
                                   [dict(op="position_srt",srt=[1,1,1,0,0,0,1,0,0],mask=0)]))
    packet=wire.payload(assembly,10,7)
    assert wire.decode(packet)==(10,7,assembly)
    assert wire.decode(wire.relocate(packet,{10:81}))==(81,7,assembly)
    assert procedural.verify(assembly)==48
    body=outward()
    assert "RetainedV12OutwardEmitCS" in body
    assert "uint3(1u,3u,2u):uint3(1u,0u,3u)" in body
    assert "normal=crossValue*rsqrt(normalSquare)" in body
    seed=procedural.seed(assembly.parts[0])
    from nw06_retained_shell_wire import topology
    for face,canonical in zip(seed.faces,topology(1).faces,strict=True):
        triangles=tuple(tuple(canonical.index(i) for i,_ in tri) for tri in procedural.corners_of(face))
        assert triangles==((1,0,3),(1,3,2))

    # Exact predicate witnesses, independent of the canonical cube positions.
    # Each outward triangle can collapse with the inward diagonal still safe.
    def admitted(points,indices):
        try:
            procedural.checked_normal(*(points[i] for i in indices))
        except ValueError as exc:
            assert "collapsed triangle" in str(exc)
            return False
        return True

    for c,d,expected in (((0,1,0),(2,0,0),(True,True,False,True)),
                         ((0,1,0),(.5,.5,0),(True,True,True,False)),
                         ((2,0,0),(0,1,0),(False,True,True,True))):
        points=((0,0,0),(1,0,0),c,d)
        assert tuple(admitted(points,t) for t in ((0,1,2),(0,2,3),*triangles))==expected


def test_palette_owner_and_reference_relocation_are_closed():
    import nw06_retained_composition_v12_layout as layout
    from nw06_retained_aperture import Aperture
    import nwp_retained_v12 as wire

    draw=layout.inherited.Geometry(8,3,0,1,1,layout.PROCEDURAL)
    sky=layout.inherited.Geometry(48,7,0,1,1,layout.SHELL)
    materials=(layout.Material(3,layout.LIT,0,1,0,(0,0,0),(1,1,1)),
               layout.Material(7,layout.UNLIT,1,2,0,(1,1,1),(.5,.5,.5)))
    batches=(layout.Batch(0,0,((layout.FRAME_POSE,1),),True),layout.Batch(1,1,((layout.IDENTITY,0),),False))
    plan=layout.plan((draw,sky),((8,8,layout.PROGRAM),(8,8,layout.DOTS)),materials,batches,
                     2,1,1,Aperture((32,16),(64,32),(2,1)))
    data=plan.encode()
    assert wire.read_header(data)==plan
    assert plan.header[16:18]==(56,24+48*2+8*6)
    identities=wire.bind(plan,plan)
    resources={i:i+9000 for i in identities["resource_ref"]}
    roots={i:i+5000 for i in identities["root_signature_ref"]}
    shaders={i:i+10000 for i in identities["shader_ref"]}
    owner,payload=wire.relocate(data,resources,roots,shaders)
    other=wire.read_header(payload)
    assert other.header[3]==owner and other.instances==plan.instances and other.header[31]==resources[plan.header[31]]
    assert wire.bind(other,plan)["shader_ref"]==shaders
    resources[plan.header[31]]=owner
    with pytest.raises(ValueError,match="header"):
        wire.read_header(wire.relocate(data,resources,roots,shaders)[1])
