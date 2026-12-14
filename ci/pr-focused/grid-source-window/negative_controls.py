"""Disposable negative source and checksummed packet donors, CPU only."""
from dataclasses import replace
import json
from struct import pack_into
import subprocess
from unittest.mock import patch

from source_inputs import compiler, put
import nw06_retained as retained
import nw06_retained_layout as abi
import nwp_package as nwp
from package_proof import bind_source, need


def changed_row(rows, original, changed):
    return [changed if row == original else row for row in rows]


def word(row, index, value):
    raw = bytearray(row.value)
    pack_into("<I",raw,4*index,value)
    return replace(row,value=bytes(raw))


def change_instruction(rows, index, operand, value):
    result = list(rows)
    original = result[index]
    operands = list(original.operands)
    operands[operand] = replace(operands[operand],value=value)
    result[index] = replace(original,operands=tuple(operands))
    return result


def reseal(model):
    fields = nwp.derive_capability_requirements(model.resources,model.initialization,model.frame,
                                                 model.shaders,model.root_signatures)
    cap = replace(model.capability,**fields,
                  emitted_shader_targets=tuple(sorted({s.target for s in model.shaders})),
                  required_init_instructions=tuple(sorted({r.opcode for r in model.initialization})),
                  required_frame_instructions=tuple(sorted({r.opcode for r in model.frame})))
    cap = replace(cap,profile_fingerprint=cap.computed_profile_fingerprint())
    with patch.object(nwp,"validate_package_model",return_value=[]):
        return nwp.encode_package(replace(model,capability=cap))


def reject(operation, label, match=None):
    try:
        operation()
    except ValueError as exc:
        need(match is None or match in str(exc),"wrong rejection for " + label)
    else:
        raise ValueError("accepted different " + label)


def invalid_sources(source):
    cases = ("missing-camera-lane","foreign-camera-lanes","signed-nan-camera","outward-position-hull","misordered-model-lane","mixed-legacy-renderer")
    for tag in cases:
        doc = compiler.load_graph(source)
        render = doc.nodes["render"]
        raw = json.loads(render.params["camera"][0])
        if tag == "missing-camera-lane":
            del raw["position"]["x"]
        elif tag == "foreign-camera-lanes":
            raw["rotation_turns"]["roll"] = raw["rotation_turns"]["z"]
        elif tag == "signed-nan-camera":
            raw["position"]["x"][0][1] = float("nan")
        elif tag == "outward-position-hull":
            raw["position"]["x"] = [[0,0],[.25,127],[.5,127],[1,0]]
        elif tag == "mixed-legacy-renderer":
            render.version = "12.0.0"
        else:
            model = doc.nodes["model2"]
            model_raw = json.loads(model.params["transforms"][0])
            model_raw["stages"][0]["terms"][0]["keys"].reverse()
            put(model,"transforms",model_raw)
        put(render,"camera",raw)
        reject(lambda:retained.read(doc),tag)
    return list(cases)


def wire_donors(models):
    direct, linked, finite = (models[arm] for arm in ("analytic","analytic-linked","finite-far"))
    table = next(p for p in direct.parameters if p.type == abi.V9_TABLE_TYPE)
    for tag,index,value in (("legacy-RDL8-magic",0,abi.V8_DRAW_MAGIC),("storage",25,511),
                            ("present-extent",26,255),("aspect",29,2),("reserved",31,1)):
        yield tag, replace(direct,parameters=changed_row(direct.parameters,table,word(table,index,value)))
    finite_table = next(p for p in finite.parameters if p.type == abi.V8_TABLE_TYPE)
    yield "relabel-RDL8-table", replace(finite,parameters=changed_row(finite.parameters,finite_table,
                                  replace(finite_table,type=abi.V9_TABLE_TYPE)))
    color = next(r for r in direct.resources if r.name == "color")
    yield "color-format", replace(direct,resources=changed_row(direct.resources,color,
                                  replace(color,format="DXGI_FORMAT_R32_FLOAT")))
    image = next(r for r in direct.resources if r.name == "image")
    yield "foreign-space", replace(direct,resources=changed_row(direct.resources,image,replace(image,binding_space=1)))
    root = next(r for r in direct.root_signatures if r.root_signature_id == 80)
    yield "foreign-graphics-root-family", replace(direct,root_signatures=changed_row(direct.root_signatures,root,
                                               replace(root,family=abi.V8_SURFACE)))
    viewport = next(i for i,op in enumerate(direct.frame) if op.opcode == "frame.set_viewport_scissor")
    centered = change_instruction(direct.frame,viewport,1,8)
    yield "centered-active-window", replace(direct,frame=centered)
    frame = list(direct.frame)
    frame.insert(viewport+2,frame.pop(viewport))
    yield "late-active-window", replace(direct,frame=frame)
    last = next(i for i,op in enumerate(linked.frame) if op.opcode == "frame.global_clock")
    frame = list(linked.frame)
    frame.insert(last,frame.pop(last+1))
    yield "alien-linked-suffix", replace(linked,frame=frame)
    relocated = next(p for p in linked.parameters if p.type == abi.V9_TABLE_TYPE)
    yield "overlapping-table-owner", replace(linked,parameters=[*linked.parameters,replace(relocated,
                 name="nw.buffer.init.99999",parameter_id=99999)])


def portable_wire_checks(models, sources, scratch, deadline):
    reader = scratch/"public-package-reader"
    results = []
    for tag,model in wire_donors(models):
        raw = reseal(model)
        reject(lambda:nwp.decode_package(raw,allow_dev=False),tag)
        path = scratch/("invalid-"+tag+".nwp")
        path.write_bytes(raw)
        output = scratch/"invalid-output.nwp"
        run = subprocess.run([str(reader),str(path),str(output),"roundtrip"],cwd=scratch,capture_output=True,
                             timeout=min(20,deadline.remaining(tag)),check=False)
        need(run.returncode == 3 and not output.exists(),f"public C++ accepted or misclassified {tag}: {run.stderr[-512:]!r}")
        results.append(tag)
    linked = models["analytic-linked"]
    index = next(i for i,op in enumerate(linked.frame) if op.opcode == "frame.select_cue")
    donor = replace(linked,frame=change_instruction(linked.frame,index,2,41739))
    raw = reseal(donor)
    donor = nwp.decode_package(raw,allow_dev=False)
    path,copy = scratch/"foreign-clock.nwp",scratch/"foreign-clock-copy.nwp"
    path.write_bytes(raw)
    run = subprocess.run([str(reader),str(path),str(copy),"roundtrip"],cwd=scratch,capture_output=True,
                         timeout=min(20,deadline.remaining("structural foreign clock")),check=False)
    need(run.returncode == 0 and copy.read_bytes() == raw,"valid alternate clock did not round-trip in C++")
    reject(lambda:bind_source("analytic-linked",sources["analytic-linked"],donor),"source-consistent foreign clock")
    return results+["source-consistent foreign clock"]


def shader_donors(models, source_roles, replay):
    expected = source_roles["analytic"]
    actual = models["analytic"].shaders
    pair = [(i,r) for i,r in enumerate(expected) if r.entry_point == "RetainedV9CameraVS"]
    index,first = pair[0]
    foreign = next(actual[j].blob for j,role in pair if role.hlsl != first.hlsl and actual[j].blob != actual[index].blob)

    def compare(hlsl, blob):
        replay.verify(hlsl=hlsl,slot=index+1000,actual_dxil=blob,entry_point=first.entry_point,target=first.target,
                      thread_group=first.thread_group,family=first.family)

    rejects = "differs from independently compiled program"
    reject(lambda:compare(first.hlsl,foreign),"swapped camera and model bank",rejects)
    landmark = "precise float2 adjusted=sourceClip+pixelCenter;"
    need(first.hlsl.count(landmark) == 1,"could not identify actual projection center")
    changed = first.hlsl.replace(landmark,"precise float2 adjusted=sourceClip+0.5*pixelCenter;")
    reject(lambda:compare(changed,actual[index].blob),"alternate near-half bias",rejects)
    return ["swapped camera and model bank","alternate near-half bias"]
