"""Nonregistered linked RDL12 verification controls over prior synthetic package evidence.

Usage: python -I -B replay_control.py SCRATCH-RESULT-OF-PACKAGE-CONTROL.
No external environment setup, DXC or device.
"""
from copy import deepcopy
from dataclasses import replace
from hashlib import blake2s, sha256
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
import nw03_compiler as compiler
import nw06_retained as retained
import nw06_retained_composition_v12_layout as layout
import nw06_retained_v12_program as program
import nw20_composition as composition
import nw20_whole_film as whole
import nwp_package as wire
import retained_sampling_shader_verify as replay

PINS = {
    "linked-typed.nwp": "8f5119aa62cc933eb5a25cf1548377e665f226897c58d759f26b7f790fb30d45",
    "linked/master.nwgraph": "346355367d3defc73a4f89d86307196ae824c723b6550623be987e66df9b87d7",
    "linked/a.nwgraph": "c4fa618a181a32f2b77a80e52b9eeffef49b9681db2084e86d2794f6cc403361",
    "linked/b.nwgraph": "3e0594830f4d3933c61a17fe16c72df59beee3523f81b796357a8164c7939004",
    "linked/neutral-clock.song.json": "363b8362c553cd9e2e9426329769e3117bb3542eb25834717815f32034350ad3",
}


def digest(raw):
    return sha256(raw).hexdigest()


def rejects(label, action, reason):
    try:
        action()
    except ValueError as error:
        assert reason in str(error), (label,str(error))
    else:
        raise AssertionError("incorrectly admitted " + label)
    print("rejected",label)


def storable(changed):
    raw=wire.encode_package(changed)
    return wire.decode_package(raw,allow_dev=True)


class Comparator:
    """Synthetic comparator; the real DXIL validator/compiler is not invoked."""
    def __init__(self, correct_blob, fake_receipt=False):
        self.correct = correct_blob
        self.compiled = set()
        self.seen = []
        self.fake_receipt = fake_receipt

    def verify(self, *, hlsl, slot, actual_dxil, entry_point, target, thread_group, family):
        key=hlsl,entry_point,target,thread_group,family
        hit=key in self.compiled
        self.compiled.add(key)
        self.seen.append((slot,digest(actual_dxil),hit))
        if actual_dxil!=self.correct:
            raise ValueError("synthetic backend observed wrong actual program")
        return {"windows_dxil_sha256": ("0"*64 if self.fake_receipt else digest(actual_dxil))}


def root51_shell_only(child, extent):
    """No kind-4 owner: stock's unused root 51 remains, word 11 stays zero."""
    child=deepcopy(child)
    render=child.nodes["render"]
    del child.nodes["cylinder"]
    del child.nodes["sphere"]
    del child.nodes["flare"]
    render.inputs={k:v for k,v in render.inputs.items() if not k.startswith("geometry_") and k!="image_2"}
    render.inputs.update(geometry_0=("sky","out"),geometry_1=("shell","out"))
    data=json.loads(render.params["surface_program"][0])
    data["materials"]=[data["materials"][1],dict(data["materials"][0],id=33)]
    data["batches"]=[dict(data["batches"][1],geometry=0),
                     dict(data["batches"][2],geometry=1,casts_shadow=True,
                          placements={"kind":"models","groups":[0]})]
    render.params["surface_program"]=[json.dumps(data)]
    scene=retained.read(child)
    assert {row[2] for row in scene.plan.geometries}=={layout.SHELL,layout.OUTWARD}
    old=program.lower(child,scene,extent)
    neutral=program._lower_typed_for_neutral(child,scene,extent)
    assert old==neutral
    assert layout.PROCEDURAL_ROOT in {r.root_signature_id for r in neutral.roots}
    assert layout.PROCEDURAL_TABLES_ROOT not in {r.root_signature_id for r in neutral.roots}
    assert not any(p.type==layout.PROCEDURAL_TABLES_TYPE for p in neutral.parameters)
    print("neutral no-kind-4 inward/outward source byte-identical to stock root51")


def main():
    scratch=Path(sys.argv[1]).resolve(strict=True)
    for name,pin in PINS.items():
        path=scratch/name
        assert path.is_file() and not path.is_symlink() and digest(path.read_bytes())==pin,name
    # The pinned neutral fixture deliberately uses the isolated test digest.
    # This is CLI-fixture setup only, never enabled by the reusable verifier.
    os.environ["NODEWERK_NW03_TEST_DIGEST"]="1"
    compiler._NW02_DIGEST_BINARY=False
    document=compiler.load_graph(scratch/"linked/master.nwgraph")
    film=composition.read(document)
    extent=(1920,1080)
    atlas=whole.overlay_atlas(film,extent)
    raster=whole.raster_inputs(film)
    source=whole._lower_raster_program(document,film,atlas,extent,raster,_neutral_v12_tables=True)
    old_source=whole.lower_program(document,film,atlas,extent)
    model=wire.decode_package((scratch/"linked-typed.nwp").read_bytes(),allow_dev=True)
    selected,proof=replay._typed_rdl12_neutral_demands(document,film,model,source,extent)
    assert tuple((p.table,p.resource,p.root,p.upload,p.dispatch,p.shader.shader_id,p.occurrences)
                 for p in proof)==(
        (19,31,3,138,210,15,((0,PINS["linked/a.nwgraph"]),(2,PINS["linked/a.nwgraph"]))),
        (19,35,3,142,266,22,((0,PINS["linked/a.nwgraph"]),(2,PINS["linked/a.nwgraph"]))),
        (67,79,21,434,506,91,((1,PINS["linked/b.nwgraph"]),)),
        (67,83,21,438,562,98,((1,PINS["linked/b.nwgraph"]),)))
    literal_code="RetainedV12ProceduralGeometryCS"
    typed_code="RetainedV12ProceduralGeometryTableCS"
    roots=whole.shader_root_ids(old_source[2])
    old_shaders=tuple(replace(actual,entry_point=code.entry_point,root_signature_id=roots[i])
                      for i,(actual,code) in enumerate(zip(model.shaders,old_source[5],strict=True),1))
    old_model=replace(model,resources=old_source[0],parameters=old_source[1],initialization=old_source[2],
                      frame=old_source[3],root_signatures=whole.program_roots(old_source[4]),shaders=old_shaders)
    requirements=wire.derive_capability_requirements(old_model.resources,old_model.initialization,
        old_model.frame,old_model.shaders,old_model.root_signatures)
    capability=replace(old_model.capability,**requirements)
    old_model=storable(replace(old_model,capability=replace(capability,
        profile_fingerprint=capability.computed_profile_fingerprint())))
    old_selected=replay.demands(document,film,old_model,old_source,extent)
    assert len(selected)==len(old_selected)
    assert tuple((p[1],p[2],p[3].entry_point,p[3].hlsl_sha256) for p in selected if p[3].entry_point!=typed_code)==tuple(
        (p[1],p[2],p[3].entry_point,p[3].hlsl_sha256) for p in old_selected if p[3].entry_point!=literal_code)
    print("bound",len(proof),"relocated typed slots, kept",len(selected)-len(proof),"other retained pairs unchanged")
    root51_shell_only(raster[0],extent)
    call=lambda m,src=source:replay._typed_rdl12_neutral_demands(document,film,m,src,extent)
    rejects("coherent legacy fresh downgrade",lambda:call(old_model,old_source),"forbids a fresh literal")
    rejects("missing typed under typed source",lambda:call(old_model),"source/actual inventory differs")
    changed=replace(model,parameters=tuple(p for p in model.parameters if p.parameter_id!=proof[0].resource))
    rejects("missing table under typed source",lambda:call(changed),"source/actual inventory differs")
    candidates=list(model.shaders)
    first,second=(x.shader.shader_id-1 for x in proof[:2])
    candidates[first],candidates[second]=candidates[second],candidates[first]
    rejects("unordered relocated shader slots",lambda:call(replace(model,shaders=tuple(candidates))),
            "wrong order, entry, stage, family, group or root")
    init=list(model.initialization)
    i,j=proof[0].upload,proof[0].dispatch
    init[i],init[j]=init[j],init[i]
    rejects("changed INIT upload/dispatch",lambda:call(replace(model,initialization=tuple(init))),"schedule disagrees")
    roots=list(model.root_signatures)
    i=proof[0].root-1
    roots[i]=replace(roots[i],blob=roots[i].blob[:-1]+bytes([roots[i].blob[-1]^1]))
    assert roots[i]!=model.root_signatures[i]
    rejects("changed serialized root",lambda:call(replace(model,root_signatures=tuple(roots))),"schedule disagrees")

    stable=proof[1].shader.blob
    assert stable==proof[3].shader.blob
    assert replay.expected_key(proof[1].code)==replay.expected_key(proof[3].code)
    engine=Comparator(stable)
    replay._compare_typed_rdl12_role(engine,proof[1])
    replay._compare_typed_rdl12_role(engine,proof[3])
    assert [r[0] for r in engine.seen]==[proof[1].shader.shader_id,proof[3].shader.shader_id]
    assert [r[2] for r in engine.seen]==[False,True]
    # The fixture has structural synthetic containers, not valid compiled DXIL.
    # A same-stage fixture donor varies only blob payload and its toy container seal.
    different=stable[:-1]+bytes([1-stable[-1]])
    other= different[:4]+blake2s(b"dxc-retail-sig:"+different[44:],digest_size=16).digest()+different[20:]
    candidates=list(model.shaders)
    index=proof[3].shader.shader_id-1
    candidates[index]=replace(candidates[index],blob=other)
    altered=storable(replace(model,shaders=tuple(candidates)))
    _,altered_proof=call(altered)
    donor=altered_proof[3]
    assert donor.windows_dxil_sha256==digest(other) and donor.code==proof[3].code
    warm=Comparator(stable)
    replay._compare_typed_rdl12_role(warm,proof[1])
    for comp,hit in ((Comparator(stable),False),(warm,True)):
        rejects(f"same-stage blob forwarded to {'warm' if hit else 'cold'} backend",
                lambda:replay._compare_typed_rdl12_role(comp,donor),"backend observed wrong actual program")
        assert comp.seen[-1]==(donor.shader.shader_id,digest(other),hit)
    rejects("bogus actual-digest receipt",
            lambda:replay._compare_typed_rdl12_role(Comparator(stable,True),proof[3]),
            "did not bind the exact actual bytes")
    print("PASS synthetic source/actual join; no actual DXIL replay")


if __name__=="__main__":
    main()

