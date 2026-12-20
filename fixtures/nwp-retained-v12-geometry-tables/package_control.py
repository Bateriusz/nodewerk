"""Nonregistered CPU-only structural NWP controls. No player or DXC."""
import ast
from copy import deepcopy
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import shutil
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
def linked_control(parent):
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
        (where/name).write_text(compiler.emit_semantic_graph_text(child),encoding="utf-8",newline="\n")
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
    (where/"neutral-clock.song.json").write_text(json.dumps(song),encoding="utf-8",newline="\n")
    master.nodes["score"].params["sha256"]=[hashlib.sha256(score).hexdigest()]
    source=where/"master.nwgraph"
    source.write_text(compiler.emit_semantic_graph_text(master),encoding="utf-8",newline="\n")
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


# Test harness only: materialize the pinned linked input without native tools.
if len(sys.argv)==3 and sys.argv[1]=="--linked-only":
    parent=Path(sys.argv[2]).resolve(strict=True)
    data=wire.encode_package(linked_control(parent))
    with (parent/"linked-typed.nwp").open("xb") as output:
        output.write(data)
    raise SystemExit(0)

if len(sys.argv)!=8:
    raise SystemExit("usage: package_control.py SCRATCH FULL FROZEN_INDEXED FROZEN_DISABLED "
                     "FULL_INDEXED_NO_INIT FROZEN_INDEXED_NO_INIT DIAGNOSTIC_TYPED_DISABLED")
parent=Path(sys.argv[1]).resolve(strict=True)
assert parent.is_dir()
readers=tuple(Path(p).resolve(strict=True) for p in sys.argv[2:])
assert len(set(readers))==6 and all(p.is_file() for p in readers)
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


cases["linked-typed"]=linked_control(parent)
names+=("linked-typed",)

# Equal lengths and dispatch footprints are not table-to-recipe authority.
torus_labels=("torus-24x37", "torus-37x24")
torus_models=[]
for label,shape in zip(torus_labels,((24,37),(37,24)),strict=True):
    graph=document(torus=shape)
    item=model(nw06_retained_v12_program._lower_typed_for_neutral(graph,nw06_retained.read(graph)))
    cases[label]=item
    torus_models.append(item)
first,second=(next(p for p in item.parameters if p.parameter_id==table.parameter_id) for item in torus_models)
assert first.type==table.type==second.type and len(first.value)==len(second.value) and first.value!=second.value
names+=torus_labels
for item,recipient,donor,label in zip(torus_models,(first,second),(second,first),torus_labels,strict=True):
    cases[label+"-foreign-table"]=replace(item,parameters=[
        replace(p,value=donor.value) if p==recipient else p for p in item.parameters])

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
    legacy_supported=0 if label in ("legacy","ordinary-common") else 42
    statuses=(expected,42 if label=="linked-typed" else expected,
              0 if label=="ordinary-common" else 42,legacy_supported,legacy_supported,legacy_supported)
    for i,(reader,status) in enumerate(zip(readers,statuses,strict=True)):
        result=subprocess.run([reader,path],text=True,capture_output=True,timeout=10)
        assert result.returncode==status,(label,reader,result.returncode,result.stderr[:360])
        if i in (3,5) and label=="typed":
            # Full diagnostic text verifies the explicit unsupported branch,
            # before reading the typed parameter blob, not an unrelated gate.
            assert result.stderr=="package_retained_table_unsupported\n",result.stderr
    print(label,len(data),hashlib.sha256(data).hexdigest(),
          "full/frozen/disabled/full-no-init/frozen-no-init/diag-typed-off",*statuses,flush=True)

# Materialize each unchanged curated module roster with no default tools path.
# This catches import-time leaks AND typed dispatch on legacy RDL12 decode.
roster_probe = """
from importlib.util import find_spec
from pathlib import Path
import sys
sys.path.insert(0,sys.argv[1])
assert find_spec("nw06_retained_procedural_tables") is None
import nwp_package
assert Path(nwp_package.__file__).parent == Path(sys.argv[1])
for path in sys.argv[2:4]:
    raw=Path(path).read_bytes()
    assert nwp_package.encode_package(nwp_package.decode_package(raw,allow_dev=True))==raw
try:
    nwp_package.decode_package(Path(sys.argv[4]).read_bytes(),allow_dev=True)
except nwp_package.PackageValidationError as error:
    assert "RDL12 typed geometry table decoder is not installed" in str(error),str(error)
else:
    raise AssertionError("typed package accepted in legacy-only roster")
assert "nw06_retained_procedural_tables" not in sys.modules
print("legacy-only roster accepted unchanged, typed role rejected")
"""
for tool,constant in (("nw11_build_bundle","TOOL_FILES"),("nw13_physical_film","HELPERS")):
    source=ast.parse((ROOT/"tools"/(tool+".py")).read_text(encoding="utf-8"))
    assignment=next(node for node in source.body if isinstance(node,ast.Assign) and
                    any(isinstance(target,ast.Name) and target.id==constant for target in node.targets))
    roster=ast.literal_eval(assignment.value)
    sandbox=parent/tool
    sandbox.mkdir()
    for name in set(roster):
        assert Path(name).name==name
        shutil.copyfile(ROOT/"tools"/name,sandbox/name)
    result=subprocess.run([sys.executable,"-I","-S","-B","-c",roster_probe,str(sandbox),
        str(parent/"legacy.nwp"),str(parent/"ordinary-common.nwp"),str(parent/"typed.nwp")],
        text=True,capture_output=True,timeout=15,env={"LC_ALL":"C"})
    assert result.returncode==0,(tool,result.returncode,result.stderr)
    print(tool,len(set(roster)),result.stdout.strip(),flush=True)
