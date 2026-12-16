"""Nonregistered CPU-only structural NWP controls. No player or DXC."""
import ast
from copy import deepcopy
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"tools"))
import nw03_compiler as compiler
import nwp_package as wire
nwp=wire
import nw06_retained, nw06_retained_v12_program, nwp_retained_v12, nwp_retained

IDENTITY=[1,1,1,0,0,0,0,0,0]
def read_method(path,name):
 tree=ast.parse((ROOT/path).read_text(encoding='utf-8')); f=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name==name)
 # Reuse pure neutral fixture helpers without importing the pytest suite.
 if name=="document":
  for node in ast.walk(f):
   if isinstance(node,ast.Constant) and node.value=="samples/theta/grid_cascade.nwgraph":
    node.value="fixtures/whole_film/projection-translation/neutral.nwgraph"
 exec(compile(ast.Module(body=[f],type_ignores=[]),path,"exec"),globals())
read_method("tests/test_nw06_procedural_delivery.py","document")
read_method("tests/test_nw03_package_contract.py","make_dxil_container")
read_method("tests/test_nw06_raster_package.py","with_capability")
doc=document(unit_box=True)
scene=nw06_retained.read(doc)
typed=nw06_retained_v12_program._lower_typed_for_neutral(doc,scene)
legacy=nw06_retained_v12_program.lower(doc,scene)
def model(leaf):
 stages={"cs_6_0":5,"vs_6_0":1,"ps_6_0":0}
 shaders=[wire.ShaderRecord(role.shader_id,role.generated.entry_point,role.generated.target,
          make_dxil_container(shader_type=stages[role.generated.target]),role.root_signature_id,
          role.generated.family,*role.generated.thread_group) for role in leaf.shaders]
 present=wire.Instruction("frame.present",(wire.InstructionOperand("resource_ref",2),))
 return with_capability(wire.NwpPackage(capability=wire.CapabilityRecord(compiler_fingerprint="sha256:v1:"+"8"*64),
         resources=leaf.resources,parameters=leaf.parameters,initialization=leaf.initialization,
         frame=[*leaf.frame_body,present],shaders=shaders,root_signatures=leaf.roots,flags=0))
if len(sys.argv)!=5:
    raise SystemExit("usage: package_control.py SCRATCH FULL FROZEN_INDEXED FROZEN_DISABLED")
parent=Path(sys.argv[1]).resolve(strict=True)
assert parent.is_dir()
readers=tuple(Path(p).resolve(strict=True) for p in sys.argv[2:])
assert len(set(readers))==3 and all(p.is_file() for p in readers)
names=("typed", "legacy", "ordinary-common")
typed_model=model(typed);legacy_model=model(legacy)
table=next(p for p in typed_model.parameters if p.type=="retained_procedural_tables_v1")
def replace_param(payload):
 return replace(typed_model,parameters=[replace(p,value=payload) if p==table else p for p in typed_model.parameters])
mutated=bytearray(table.value);struct.pack_into("<I",mutated,12,3)
one=document()
one_input=one.nodes["cylinder"].params["recipe"]
one_payload=json.loads(one_input[0])
one_payload["parts"][0]["steps"]=[dict(op="repeat_normal_offset",srt=IDENTITY,count=1,offset=.125)]
one.nodes["cylinder"].params["recipe"]=[json.dumps(one_payload)]
count_one=model(nw06_retained_v12_program._lower_typed_for_neutral(one,nw06_retained.read(one)))
common=wire.make_test_package(shader_blob=make_dxil_container(),specialization_count=2)
cases={"typed":typed_model,"legacy":legacy_model,"typed-with-nonowner":count_one,"ordinary-common":common,
       "foreign-ordinal":replace_param(bytes(mutated))}
names+=("typed-with-nonowner",)
root=next(r for r in typed_model.root_signatures if r.root_signature_id==53)
wrong=tuple(replace(b,slot=2) if b.root_parameter==5 else b for b in root.bindings)
cases["root-blob"]=replace(typed_model,root_signatures=[replace(r,blob=wire.make_root_signature_blob(r.family,wrong)) if r==root else r for r in typed_model.root_signatures])
init=list(typed_model.initialization)
before=next(j for j,op in enumerate(init) if op.opcode=="init.upload_resource" and op.operands[0].value==table.parameter_id)
init.append(init.pop(before))
cases["late-upload"]=replace(typed_model,initialization=init)
init=list(typed_model.initialization)
at=next(j for j,op in enumerate(init) if op.opcode=="init.set_descriptor_table" and op.operands[0].value==5 and op.operands[2].value==180)
init[at]=replace(init[at],operands=[*init[at].operands[:2],wire.InstructionOperand("resource_ref",183)])
cases["wrong-binding"]=replace(typed_model,initialization=init)
frame_touch=wire.Instruction("frame.barrier",(wire.InstructionOperand("u32",14),
                                             wire.InstructionOperand("resource_ref",180)))
cases["frame-touch"]=replace(typed_model,frame=[*typed_model.frame[:-1],frame_touch,typed_model.frame[-1]])

# Source-semantic divergence that the native bounded structural readers
# deliberately do not claim to reflect/recompute.
uv=struct.unpack_from("<I",table.value,4*(16+6+2*6))[0]
changed=bytearray(table.value)
struct.pack_into("<f",changed,uv*4,.125)
assert changed!=table.value
cases["source-only-uv"]=replace_param(bytes(changed))

def linked_control():
    import os
    import nw13_audio
    import nw20_composition
    import nw20_whole_film as whole

    compiler._NW02_DIGEST_BINARY=False
    os.environ["NODEWERK_NW03_TEST_DIGEST"]="1"
    where=parent/"linked"
    where.mkdir()
    fixtures=ROOT/"fixtures/whole_film/projection-translation"
    for name,child in (("a.nwgraph",document(unit_box=True)),("b.nwgraph",document())):
        child.settings.update(nw06_output_width="1920",nw06_output_height="1080")
        (where/name).write_text(compiler.emit_semantic_graph_text(child),encoding="utf-8")
    master=compiler.load_graph(fixtures/"neutral-film.nwgraph")
    template=master.nodes.pop("plate")
    prior="clips"
    for cue,name in (("open","a.nwgraph"),("peer","b.nwgraph"),("return","a.nwgraph")):
        node=deepcopy(template)
        node.node_id=cue
        node.params=dict(production=[name],duration=["1000"],local_start=["0"],label=[cue])
        node.inputs={"previous":(prior,"out")}
        master.nodes[cue]=node
        prior=cue
    master.nodes["sequence"].inputs["clips"]=(prior,"out")
    song=json.loads((fixtures/"neutral-clock.song.json").read_bytes())
    song["duration_ticks"]=3000
    score=nw13_audio.compile_to_nwas(song)
    (where/"neutral-clock.song.json").write_text(json.dumps(song),encoding="utf-8")
    master.nodes["score"].params["sha256"]=[hashlib.sha256(score).hexdigest()]
    source=where/"master.nwgraph"
    source.write_text(compiler.emit_semantic_graph_text(master),encoding="utf-8")
    source_doc=compiler.load_graph(source)
    film=nw20_composition.read(source_doc)
    extent=(1920,1080)
    atlas=whole.overlay_atlas(film,extent)
    res,params,init,frames,roots,hlsl,_=whole._lower_raster_program(
        source_doc,film,atlas,extent,whole.raster_inputs(film),_neutral_v12_tables=True)
    roots=whole.program_roots(roots)
    root_ids=whole.shader_root_ids(init)
    stages={"cs_6_0":5,"vs_6_0":1,"ps_6_0":0}
    shaders=[wire.ShaderRecord(i,s.entry_point,s.target,make_dxil_container(shader_type=stages[s.target]),
                               root_ids[i],s.family,*s.thread_group) for i,s in enumerate(hlsl,1)]
    m=with_capability(wire.NwpPackage(capability=wire.CapabilityRecord(compiler_fingerprint="sha256:v1:"+"8"*64),
        resources=res,parameters=params,initialization=init,frame=frames,root_signatures=roots,shaders=shaders,
        audio_song=film.score,flags=wire.linked_film_flags(params)))
    own=nwp_retained.parse_ownership(m)
    assert len(own.banks)==2 and len(own.body_spans)==3
    first,peer,last=(frames[a:b] for a,b in own.body_spans)
    assert first==last and first!=peer
    assert own.banks[0].resources.isdisjoint(own.banks[1].resources)
    fp=nw06_retained_v12_program.fingerprint_entries(params)
    entries=[r for bank in fp for r in bank["recipes"] if r["type"]=="retained_procedural_tables_v1"]
    assert len(fp)==2 and len(entries)==4 and len({r["resource_id"] for r in entries})==4
    assert all(r["shader_register"]==1 and r["root_parameter"]==5 for r in entries)
    return m


cases["linked-typed"]=linked_control()
names+=("linked-typed",)
for label,m in cases.items():
    expected=0 if label in names or label=="source-only-uv" else 42
    if label in names:
        data=wire.encode_package(m)
        assert wire.encode_package(wire.decode_package(data,allow_dev=True))==data
    else:
        with patch.object(wire,"validate_package_model",return_value=[]):
            data=wire.encode_package(with_capability(m))
        try:
            wire.decode_package(data,allow_dev=True)
        except wire.PackageValidationError:
            pass
        else:
            raise AssertionError("portable accepted "+label)
    path=parent/(label+".nwp")
    with path.open("xb") as f:
        f.write(data)
    # Frozen readers intentionally do not admit the linked audio format minor.
    statuses=(expected,42 if label=="linked-typed" else expected,
              0 if label=="ordinary-common" else 42)
    for reader,status in zip(readers,statuses,strict=True):
        result=subprocess.run([reader,path],text=True,capture_output=True,timeout=10)
        assert result.returncode==status,(label,reader,result.returncode,result.stderr[:360])
    print(label,len(data),hashlib.sha256(data).hexdigest(),
          "full/frozen/disabled",*statuses,flush=True)
