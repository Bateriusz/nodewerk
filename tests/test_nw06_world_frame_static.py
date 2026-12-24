"""Private static WorldFrame source/role witness, no actual caller or device."""
import dataclasses as dc
from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path
from unittest.mock import patch

import unittest

import nw03_compiler as compiler
import nw06_retained as retained
import nw06_retained_layout as abi
import nw06_retained_mesh as mesh
import nw06_retained_shaders as shaders
import nw06_static_retained as static
import nw06_world_frame_source as wf
import nw06_world_frame_static as proof
from nw06_world_frame import WorkBudget


ROOT=Path(__file__).resolve().parents[1]
REQUEST=proof.StaticRequest(48000,(1920,1080),(16,9),"uv0_wrap_aniso4_v1","receiver",800,1)


def expect(condition):
    if not condition:
        raise AssertionError("static WorldFrame witness failed")


def original():
    raw=(ROOT/"fixtures/graphs/channels15/neutral-static-lit.nwgraph").read_bytes()
    expect(hashlib.sha256(raw).hexdigest()=="8519bb60672246163be5117b33525d5dda6d28ea5f2c405667df470d215c4df2")
    owner=None
    pay={}
    for line in raw.decode().splitlines():
        if line.startswith("node "):
            owner=line.split()[1]
        if line.strip().startswith("param "):
            row,error=compiler._nw06_setting_tokens(line,compiler._tokenize_line(line),parameter_label="detached token")
            expect(not error)
            if row[1] in ("recipe","camera","lights","grade","receiver_materials"):
                expect(len(row)==3)
                pay[(owner,row[1])]=row[2]
    return wf.SourceTokens("pattern","mesh","render","present",pay[("pattern","recipe")],pay[("mesh","recipe")],
                           pay[("render","camera")],pay[("render","lights")],pay[("render","grade")],pay[("render","receiver_materials")])


def make(a="255.75",b="256.25",rotation=-.25,range_=1):
    source=original()
    asm=json.loads(source.mesh_recipe)
    asm["prototypes"]=asm["prototypes"][:1]
    asm["placements"]=asm["placements"][:1]
    asm["transform"]=[.125,.125,.125,0,0,.125,"@B@",0,0]
    cam=json.loads(source.camera)
    for row in cam["keys"]:
        row["position"]=["@A@",0,-2]
    lit=json.loads(source.lights)
    lit["rows"][0].update(position=["@A@",0,-2],rotation_turns=[0,rotation,0],range=range_)
    lit["rows"][1].update(position=["@A@",0,-2],range=4)
    def encode(v):
        return json.dumps(v,separators=(",",":"),ensure_ascii=False).replace('"@A@"',a).replace('"@B@"',b)
    return dc.replace(source,mesh_recipe=encode(asm),camera=encode(cam),lights=encode(lit))


def budgets(source, factor=2):
    texts=tuple(getattr(source,key) for key in source.__dataclass_fields__)
    return (wf.SourceBudget(factor*sum(map(len,texts)),factor*sum(len(s.encode()) for s in texts)),
            WorkBudget(sum(len(s.encode()) for s in texts),15*98*48))


def run(source,request=REQUEST):
    b,c=budgets(source)
    result=proof.derive_static_evidence(source,b,c,request)
    expect(b.scan_chars==b.materialization_bytes==0)
    return result


def view(v):
    if type(v) is proof.FrozenMap:
        return {k:view(x) for k,x in v.fields}
    if type(v) is proof.FrozenSequence:
        return [view(x) for x in v.items]
    return v


def payloads(result):
    return {(r.owner,r.parameter):view(r.value) for r in result.projected}


def seam():
    return run(make())


def far():
    return run(make("72057594037927936","72057594037927936.5"))


def check_actual_neutral_seam_far_roles_and_provenance(seam,far):
    expect(seam.source.owner_seal=="cb02e7933ce6fb8dd9af9aea9e208160b1163cb14174fad516d60811486c1fad")
    expect(far.source.owner_seal=="327ade8b747523da3b2b81efa37916657ae1d7951d0b0eda90569be5987e6be1")
    expect(seam.source.origin!=far.source.origin)
    expect(seam.source.assembly_translation.axes[0].absolute!=far.source.assembly_translation.axes[0].absolute)
    expect(seam.source.assembly_translation.axes[0].relative_quanta==far.source.assembly_translation.axes[0].relative_quanta==1<<23)
    expect(seam.source.assembly_translation.axes[0].binary32_bits==far.source.assembly_translation.axes[0].binary32_bits==0x3f000000)
    expect(float("72057594037927936")==float("72057594037927936.5"))
    expect(seam.projected==far.projected and seam.roles==far.roles and seam.resources==far.resources)
    expect(len(seam.roles)==60 and len({(r.entry,r.target,r.hlsl_sha256) for r in seam.roles})==46)
    expect((seam.roots,len(seam.resources),sum(r.size_bytes for r in seam.resources),
            max(r.size_bytes for r in seam.resources),seam.parameter_bytes,seam.initialization_count,seam.frame_count)==(
                10,40,63882244,33177600,2112,211,138))
    expect([r.hlsl_sha256 for r in seam.roles if r.entry=="RetainedStaticCS"]==
           ["8e2566518f73f988a161233db73a05bde7e1e04e3e0fbd4d566917d19749eb21"])
    expect(sum(r.entry=="RetainedShadowVS" for r in seam.roles)==12)
    expect(sum(r.entry=="RetainedLightPS" for r in seam.roles)==2)
    v=payloads(seam)
    stock=original()
    expect(v[("pattern","recipe")]==json.loads(stock.texture_recipe))
    expect(v[("render","grade")]==json.loads(stock.grade))
    expect(v[("render","receiver_materials")]==json.loads(stock.receiver_materials))
    expect(v[("mesh","recipe")]["transform"][6:]==[.5,0,2])
    expect(all(r["position"]==[0,0,0] for r in v[("render","lights")]["rows"]))


def check_conservative_covered_directional_clamp(seam,far):
    for result in (seam,far):
        expect((result.directional_axis,result.directional_plane)==(0,31))
        expect(result.interpolated_bounds[0].lo > Fraction(1,4))
        expect(result.local_preclamp.lo > Fraction(71,2))
        expect(result.absolute_preclamp.lo > 31)
        expect(len(result.zero_voxel_indices)==1024)
        expect(set(result.zero_voxel_indices)=={31+32*y+1024*z for y in range(32) for z in range(32)})
        expect(all(proof.volume_voxel((i&31,(i>>5)&31,i>>10))==0 for i in result.zero_voxel_indices))
    expect(seam.vertex_bounds[0].lo < Fraction(0.36741748452186584) <
           Fraction(0.5441941618919373) < seam.vertex_bounds[0].hi)


def check_negative_seam_same_zero_plane():
    r=run(make("-255.75","-256.25",rotation=.25))
    expect((r.directional_axis,r.directional_plane)==(0,0))
    expect(r.source.assembly_translation.axes[0].relative_quanta==-(1<<23))
    expect(r.local_preclamp.hi<0 and r.absolute_preclamp.hi<0)
    expect(set(r.zero_voxel_indices)=={32*y+1024*z for y in range(32) for z in range(32)})


def check_unit_grid_positive():
    def grid(d):
        d["prototypes"][0].update(kind="grid",tessellation=[1,1,1],flags=1,
                                  srt=[1,1,1,.25,0,0,0,0,0])
    result=run(mutate(make(),"mesh_recipe",grid))
    expect(len(result.roles)==60 and len(result.resources)==40)
    expect((result.directional_axis,result.directional_plane)==(0,31) and
           result.local_preclamp.lo>31)


def check_point_shadow_actual_interior_cpu_witness(seam):
    # Independent use of the immutable projected payload, not a caller
    # supplied scene or a sample substituted for the full clamp admission.
    v=payloads(seam)
    recipe=retained.assembly(v[("mesh","recipe")],version=2)
    proto=recipe["prototypes"][0]
    top=shaders._topology(proto)
    active=mesh.assembly_faces(recipe,triangle_limit=abi.MAX_V2_PRODUCER_TRIANGLES)
    faces=[]
    for _,_,face in active:
        vertices,_,_=static._primitive32(proto,top[face.source_face])
        faces.append((face.source_face,tuple(static._srt32(p,recipe["transform"]) for p in vertices)))
    expect(len(faces)==6)
    front=[(i,p) for i,p in faces if all(v[2]==1.9375 for v in p)]
    expect(len(front)==1 and front[0][0]==1)
    pts=front[0][1]
    xp,yp=1411,496
    point=((2*(xp+.5)/1920-1)*1.9375/2,(1-2*(yp+.5)/1080)*1.9375/(2*(16/9)),1.9375)
    def margin(p):
        cross=[(b[0]-a[0])*(p[1]-a[1])-(b[1]-a[1])*(p[0]-a[0])
               for a,b in zip(pts,pts[1:]+pts[:1])]
        expect(min(cross)>0 or max(cross)<0)
        return min(map(abs,cross))
    expect(math.isclose(margin(point),.0077693410289627765,rel_tol=1e-12,abs_tol=1e-12))
    n=mesh.unit(mesh.cross(mesh.sub(pts[1],pts[0]),mesh.sub(pts[2],pts[0])))
    lambert=mesh.dot(n,mesh.unit(mesh.mul(point,-1)))
    expect(n==(0.,0.,-1.) and math.isclose(lambert,.9732104216407289,rel_tol=1e-12,abs_tol=1e-12))
    q=[min(31,max(0,(.5+x/8)*32-.5)) for x in point]
    base=[math.floor(x) for x in q]
    f=[x-i for x,i in zip(q,base)]
    samples=[]
    att=0.
    for z in (0,1):
        for y in (0,1):
            for x in (0,1):
                bits=x,y,z
                voxel=proof.volume_voxel(tuple(min(i+j,31) for i,j in zip(base,bits)))
                samples.append(voxel)
                att+=voxel/255*math.prod(fr if bit else 1-fr for fr,bit in zip(f,bits))
    expect(samples==[197,194,198,195,180,177,181,178])
    expect(math.isclose(att,.7547380514705881,rel_tol=1e-12,abs_tol=1e-12))
    expect(4*att*lambert>1)
    forward,up=shaders.FACES[4]
    right=mesh.cross(up,forward)
    uv=(mesh.dot(point,right)/point[2]*.5+.5,-mesh.dot(point,up)/point[2]*.5+.5)
    pixel=tuple(math.floor(x*512) for x in uv)
    expect(pixel==(316,250))
    dx=2*(pixel[0]+.5)/512-1
    dy=1-2*(pixel[1]+.5)/512
    shadow=tuple(1.9375*(forward[i]+dx*right[i]+dy*up[i]) for i in range(3))
    expect(math.isclose(margin(shadow),.007401659891002055,rel_tol=1e-12,abs_tol=1e-12))
    expect(shadow[2]==point[2])
    depth=4/(4-.125)-.125*4/(4-.125)/point[2]
    expect(math.isclose(depth,.9656607700312174,rel_tol=1e-12,abs_tol=1e-12))
    expect(v[("render","lights")]["shadow_bias"]>0)


def mutate(source,field,action):
    obj=json.loads(getattr(source,field))
    action(obj)
    return dc.replace(source,**{field:json.dumps(obj,separators=(",",":"))})


def refuse(source,request=REQUEST,match=None):
    b,c=budgets(source)
    with patch.object(static,"lower_program",side_effect=AssertionError("role projection before refusal")) as role:
        with unittest.TestCase().assertRaisesRegex(ValueError,match) if match is not None else unittest.TestCase().assertRaises(ValueError):
            proof.derive_static_evidence(source,b,c,request)
        role.assert_not_called()


DENIALS=[
    (make(rotation=0,range_=8),"support"), # Sol actual sampled-zero counterexample
    (make(rotation=-.25,range_=8),"support"), # same direction, local nonzero support
    (make("-255.75","-255.25"),"support"), # different clamp planes
    (mutate(make(),"camera",lambda d:d["keys"][1]["rotation_turns"].__setitem__(1,.01)),"camera"),
    (mutate(make(),"camera",lambda d:d["keys"][1]["position"].__setitem__(0,256.25)),"camera"),
    (mutate(make(),"camera",lambda d:d["keys"][1].__setitem__("zoom",3)),"camera"),
    (mutate(make(),"mesh_recipe",lambda d:d["transform"].__setitem__(8,-2)),"near/far"),
    (mutate(make(),"mesh_recipe",lambda d:d["transform"].__setitem__(7,2)),"clip support"),
    (mutate(make(),"mesh_recipe",lambda d:d["transform"].__setitem__(7,130)),"position exceeds"),
    (mutate(make(),"mesh_recipe",lambda d:d["placements"][0]["steps"].append({"op":"invert"})),"placement steps"),
    (mutate(make(),"mesh_recipe",lambda d:d["prototypes"][0].__setitem__("tessellation",[3,3,3])),"unit-lattice"),
    (mutate(make(),"mesh_recipe",lambda d:d["prototypes"][0].update(kind="cylinder8",tessellation=[8,1,1],flags=0)),"unit-lattice"),
    (mutate(make("255.75","383.6875"),"mesh_recipe",lambda d:d["transform"].__setitem__(5,0)),"emitted finite local"),
    (mutate(make("255.75","255.78125"),"mesh_recipe",lambda d:d["transform"].__setitem__(5,0)),"support"),
    (mutate(make("255.75","-3839.75"),"mesh_recipe",lambda d:(d["prototypes"][0].__setitem__("srt",[.001,.001,.001,0,0,0,4096,0,0]),
        d.__setitem__("transform",[1,1,1,0,0,0,-3839.75,0,0]))),"rounding/cancellation"),
    (dc.replace(make(),mesh_owner="pattern"),"distinct"),
    (dc.replace(make(),grade='{"c0":[1,1,1],"c1":[1,1,1],"gain":'+ "9"*10000 + "}"),"stock scalar domain"),
    (dc.replace(make(),camera=make().camera.replace('"time_scale":1','"time_scale":1,"time_scale":1')),"duplicate"),
]
def check_pre_role_denials():
    for source,why in DENIALS:
        refuse(source,match=why)


def check_actual_sol_counterexample_arithmetic():
    # q=.5+(model-c4)/(2*range), range8, c4=(0,0,1),
    # absolute p=(256.25,0,1), relative p=(.5,0,1).
    # At local x=16.5, y/z=15.5, actual stock voxel weights yield 253.5.
    abs_support=min(31,max(0,(.5+256.25/16)*32-.5))
    local_support=(.5+.5/16)*32-.5
    expect(abs_support==31 and local_support==16.5)
    s=sum(proof.volume_voxel((x,y,z)) for x in (16,17) for y in (15,16) for z in (15,16))/8
    expect(s==253.5 and math.isclose(s/255,.9941176470588236,rel_tol=1e-12,abs_tol=1e-12))


def check_legacy_bound_and_invalid_immutable_request():
    source=make()
    refuse(source,dc.replace(REQUEST,extent=(3840,2160)),match="buffer limit")
    refuse(source,dc.replace(REQUEST,extent=[1920,1080]),match="immutable")
    refuse(source,dc.replace(REQUEST,aspect=(16,18)),match="scalar")
    refuse(source,dc.replace(REQUEST,sampling="other"),match="scalar")
    refuse(source,dc.replace(REQUEST,frame_step_denominator=0),match="integer")


def check_budget_authority_and_mutability_denied(seam):
    raw=make()
    b,c=budgets(raw,1)
    with patch.object(static,"lower_program",side_effect=AssertionError) as role:
        with unittest.TestCase().assertRaisesRegex(ValueError,"allowance"):
            proof.derive_static_evidence(raw,b,c,REQUEST)
        with unittest.TestCase().assertRaisesRegex(ValueError,"fresh source"):
            proof.derive_static_evidence(seam.source,*budgets(raw),REQUEST)
        typed=payloads(seam)
        typed[("mesh","recipe")]["transform"][6]=99.0
        with unittest.TestCase().assertRaisesRegex(ValueError,"fresh source"):
            proof.derive_static_evidence(typed,*budgets(raw),REQUEST)
        role.assert_not_called()
    with unittest.TestCase().assertRaises(TypeError): vars(seam)
    with unittest.TestCase().assertRaises(TypeError): vars(seam.projected[0].value)
    with unittest.TestCase().assertRaises(TypeError): vars(seam.source.origin[0])
    expect(payloads(seam)[("mesh","recipe")]["transform"][6]==.5)
    # Python Fraction has writable private slots; the evidence exposes only
    # immutable numerator/denominator pairs, and fresh rational copies.
    before=seam.local_preclamp.lo
    exposed=seam.local_preclamp.lo
    exposed._numerator=0
    expect(seam.local_preclamp.lo==before and seam.local_preclamp.lo>31)
    with unittest.TestCase().assertRaises(TypeError): vars(seam.local_preclamp)
    changed=run(mutate(raw,"lights",lambda d:d["rows"][1].__setitem__("gain",2)))
    expect(changed.source.owner_seal!=seam.source.owner_seal)
    expect(changed.roles!=seam.roles)
    expect(changed.resources==seam.resources)



class TestStaticWorldFrame(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.seam=seam()
        cls.far=far()

    def test_actual_neutral_seam_far_roles_and_provenance(self):
        check_actual_neutral_seam_far_roles_and_provenance(self.seam,self.far)

    def test_conservative_covered_directional_clamp(self):
        check_conservative_covered_directional_clamp(self.seam,self.far)

    def test_negative_seam_same_zero_plane(self):
        check_negative_seam_same_zero_plane()

    def test_unit_grid_positive(self):
        check_unit_grid_positive()

    def test_point_shadow_actual_interior_cpu_witness(self):
        check_point_shadow_actual_interior_cpu_witness(self.seam)

    def test_pre_role_denials(self):
        for source,why in DENIALS:
            with self.subTest(why=why):
                refuse(source,match=why)

    def test_actual_sol_counterexample_arithmetic(self):
        check_actual_sol_counterexample_arithmetic()

    def test_legacy_bound_and_invalid_immutable_request(self):
        check_legacy_bound_and_invalid_immutable_request()

    def test_budget_authority_and_mutability_denied(self):
        check_budget_authority_and_mutability_denied(self.seam)

if __name__=="__main__":
    unittest.main()
