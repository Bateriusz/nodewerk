"""Disposable PR272 proof, exact protocol R1 (7715380198).

The focused selector is the only Windows producer. Linux reception consumes
the original attempt ZIP, never an export. All subprocess lifetime policy is
owned by runner_budget/LinuxOwner. No work occurs on import. Remove this file,
its literal reference and its selector before final shipping qualification.
"""
from __future__ import annotations

import argparse
from array import array
from contextlib import contextmanager
from dataclasses import replace
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zipfile

ROOT = Path(__file__).resolve().parents[3]
SELF = Path(__file__).resolve()
REFERENCE = SELF.with_name("theta_stageb_native_reference.json")
REFERENCE_SHA = "920753387fb047187518932abc813a0591164ecf463fedbf4e96ea1a900da482"
ENGINE = "32005fd0a2733af8229838a09abfb29aeab0b1dd"
SELECTOR = "tests/pr_focused/focused_theta_stageb_shell.py::test_ordered_shell_native"
PATHS = (SELECTOR.split("::")[0], SELF.relative_to(ROOT).as_posix(), REFERENCE.relative_to(ROOT).as_posix())
ROLE = "theta-stageb-shell-native-r1"
NAMES = ("near", "open", "bad-depth", "outward", "authored-operands")
POSITIVES = ("near", "open", "authored-operands")
NEGATIVES = ("shell-owner", "shell-fan", "dots-count", "owner-version", "scratch-parity",
             "dispatch-count", "missing-upload", "root-slot")
MIB = 1024**2
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]


def need(condition, message):
    if not condition:
        raise ValueError("theta stage B: " + message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def read(path, cap=16*MIB):
    path = Path(path)
    need(path.is_file() and not path.is_symlink() and path.stat().st_size <= cap,
         "missing, linked or oversized file: " + str(path))
    return path.read_bytes()


def identity(path, cap=16*MIB):
    raw = read(path, cap)
    return {"bytes": len(raw), "sha256": sha(raw)}


def obj(path, cap=16*MIB):
    return json.loads(read(path, cap))


def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()
    need(len(raw) <= 16*MIB, "receipt size")
    path.write_bytes(raw)


def reference():
    raw = read(REFERENCE, 256*1024).replace(b"\r\n",b"\n")
    need(sha(raw) == REFERENCE_SHA, "reviewed reference changed")
    r = json.loads(raw)
    need(r["schema"] == "theta-stageb-native-reference-v1" and
         r["authority"]["engine_head"] == ENGINE, "reference authority")
    return r


def remaining(end, stage):
    left = end - time.monotonic()
    need(math.isfinite(end) and left > 0, "observer expired: " + stage)
    return left


def publish_first_cause(out, value):
    """Publish one complete receipt atomically; concurrent losers never replace it."""
    path = Path(out) / "first-cause.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()
    need(len(raw) <= 16*MIB, "first cause size")
    descriptor, temporary = tempfile.mkstemp(prefix=".first-cause-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            # Same-directory hard-link publication is atomic and refuses an
            # existing target on Windows NTFS and Linux. A final-path O_EXCL
            # write would expose an incomplete JSON document to other workers.
            os.link(temporary, path)
        except FileExistsError:
            return False
        return True
    finally:
        Path(temporary).unlink(missing_ok=True)


def first_cause(out, stage, error):
    publish_first_cause(out, {"stage": stage, "type": type(error).__name__, "message": str(error),
                             "notes": getattr(error, "__notes__", []), "monotonic": time.monotonic()})
    print(f"FAIL theta {stage}: {error}", flush=True)


@contextmanager
def heartbeat(label):
    """Logging only; the stock owner retains all process/deadline authority."""
    stopped = threading.Event()
    began = time.monotonic()
    def report():
        while not stopped.wait(10):
            try:print(f"PROGRESS theta {label} elapsed={time.monotonic()-began:.3f}s",flush=True)
            except (OSError,ValueError):pass
    thread = threading.Thread(target=report,name="theta-progress",daemon=True)
    thread.start()
    try:yield
    finally:
        stopped.set();thread.join(timeout=1)


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, timeout=15).decode().strip()


def source_binding(*, published=True):
    r = reference()
    head, tree = git("rev-parse", "HEAD"), git("rev-parse", "HEAD^{tree}")
    if published:
        need(not git("status", "--porcelain", "--untracked-files=no"), "dirty reviewed source")
        need(set(git("diff", "--name-only", "--no-renames", ENGINE, head).splitlines()) == set(PATHS),
             "proof may change only its three disposable paths")
        need(subprocess.run(["git", "merge-base", "--is-ancestor", ENGINE, head], cwd=ROOT,
                            timeout=15).returncode == 0, "foreign proof ancestry")
    result = {}
    entries = r["tool_pins"]["source_inputs"]
    requested = "".join(f"{head}:{p}\n" for p in entries).encode()
    packet = subprocess.check_output(["git", "cat-file", "--batch"], input=requested,
                                     cwd=ROOT, timeout=15)
    offset = 0
    for path, expected in entries.items():
        newline = packet.index(b"\n", offset)
        blob, kind, size = packet[offset:newline].decode().split()
        offset = newline + 1
        data = packet[offset:offset+int(size)]
        offset += int(size) + 1
        raw = read(ROOT/path)
        need(kind == "blob" and blob == expected["git_blob"] and sha(data) == expected["sha256"],
             "source dependency changed: " + path)
        need(raw == data or raw == data.replace(b"\n", b"\r\n"), "unexplained checkout bytes: " + path)
        result[path] = {"git_blob": blob, "canonical_sha256": sha(data), "raw_sha256": sha(raw),
                        "checkout_transform": "identity" if raw == data else "LF-to-CRLF"}
    need(offset == len(packet), "unconsumed Git source bytes")
    return {"head": head, "tree": tree, "engine": ENGINE, "inputs": result,
            "proof": {p: identity(ROOT/p) for p in PATHS}}


def sources(out):
    for name, row in reference()["sources"].items():
        raw = row["text"].encode()
        need(sha(raw) == row["sha256"], "frozen operand bytes")
        path = Path(out)/"sources"/(name+".nwgraph")
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            need(read(path) == raw, "existing source differs")
        else:
            path.write_bytes(raw)


def generated_sources(name):
    import nw03_compiler as compiler
    import nw05_optimizer as optimizer
    import nw06_retained as retained
    r = reference()["sources"][name]
    doc, diagnostics = compiler.parse_graph_text(r["text"], source_name=name+".nwgraph")
    need(doc is not None and not diagnostics, "ordinary source admission: " + name)
    optimized = optimizer.optimize_graph(doc)
    materialized = optimized.materialize_document(apply_accepted_fusions=False)
    leaf = retained.lower_program(materialized)
    shaders = list(leaf.shaders)
    rows = [{"id": s.shader_id, "entry": s.generated.entry_point, "target": s.generated.target,
             "group": list(s.generated.thread_group), "family": s.generated.family, "root": s.root_signature_id,
             "hlsl_sha256": s.generated.hlsl_sha256, "hlsl_bytes": len(s.generated.hlsl.encode())} for s in shaders]
    need(rows == r["roster"], "frozen source/HLSL roster differs: " + name)
    return materialized, optimized.ir_sha256(), leaf, shaders


def donor_hlsl(name, hlsl):
    if name == "bad-depth":
        old = "view.z-asfloat(0x3e000000u)"
        new = "view.z-asfloat(0x3e000000u)*view.z"
    elif name == "outward":
        old = "uint3 aliases=uint3(ShellRecipe[face+fan.x],ShellRecipe[face+fan.y],ShellRecipe[face+fan.z]);"
        new = old + " aliases=aliases.xzy;"
    else:
        raise ValueError("unknown donor")
    need(hlsl.count(old) == 1, "donor must change one frozen HLSL expression: " + name)
    return hlsl.replace(old, new)


@contextmanager
def exact_leaf(materialized, leaf):
    import nw06_retained as retained
    import nw03_compiler as compiler
    original = retained.lower_program
    frozen = compiler.emit_semantic_graph_text(materialized)
    def reuse(doc, *args, **kwargs):
        if doc is materialized and args in ((), ((128,72),)) and not kwargs:
            need(compiler.emit_semantic_graph_text(doc) == frozen, "changed admitted source")
            return leaf
        return original(doc, *args, **kwargs)
    retained.lower_program = reuse
    try:
        yield
    finally:
        retained.lower_program = original


def model_sources(name, model):
    import nw06_retained as retained
    import nwp_package as wire
    materialized, semantic, leaf, generated = generated_sources(name)
    actual = {s.shader_id: s for s in model.shaders}
    need(set(actual) == {s.shader_id for s in generated}, "actual role inventory: " + name)
    rows = []
    for role in generated:
        g = role.generated
        s = actual[role.shader_id]
        need((s.entry_point, s.target, s.family, s.root_signature_id,
              (s.thread_group_x,s.thread_group_y,s.thread_group_z)) ==
             (g.entry_point,g.target,g.family,role.root_signature_id,tuple(g.thread_group)),
             "actual role/root/binding differs")
        rows.append({"shader_id": role.shader_id, "entry_point": g.entry_point, "target": g.target,
                     "family": g.family, "hlsl_sha256": g.hlsl_sha256, "blob": s.blob,
                     "measured_dxc_version": model.capability.toolchain_dxc_version})
    with exact_leaf(materialized, leaf):
        expected = retained.build_package(materialized, rows, (128,72), semantic_digest=semantic,
                                          allow_test_payloads=False)
    need(model == expected and model.flags == 1, "complete source/model/fingerprint mismatch: " + name)
    need(wire.encode_package(model) == wire.encode_package(expected), "complete serialization mismatch")
    return generated


def ownership_views(model, name):
    import nwp_retained
    import nwp_retained_v8
    import nw06_retained_layout as abi
    import nw06_retained_shell_wire as shell
    import nw06_retained_dots as dots
    banks = nwp_retained.parse_ownership(model).banks
    need(len(banks) == 1 and banks[0].version == 10, "actual RDLA owner")
    table = banks[0].table
    parameter, = [p for p in model.parameters if p.parameter_id == table and p.type == abi.V10_TABLE_TYPE]
    shape = nwp_retained_v8.read_header(parameter.value, version=banks[0].version)
    shell_row, = [row for row in shape.geometries if row[2] == 3]
    dots_row, = [row for row in shape.images if row[6] == 2]
    ordinals = {shell.TYPE: shell_row[0], dots.TYPE: dots_row[0]}
    for kind in (shell.TYPE, dots.TYPE):
        parameter, = [p for p in model.parameters if p.type == kind]
        need(struct.unpack_from("<2I", parameter.value, 8) == (table,ordinals[kind]), "typed recipe owner")
        need(any(op.opcode == "init.upload_resource" and op.operands[0].value == parameter.parameter_id
                 for op in model.initialization), "typed INIT upload")
    resources = {x.resource_id: x for x in model.resources}
    spec = next(p for p in reference()["protocol"]["packages"] if p["name"] == name)
    views = {k: reference()["raw"]["views"][k] for k in spec["raw_views_after_first_frame"]}
    for key, v in views.items():
        need(v["resource"] in resources and v["offset"]+v["length"] <= resources[v["resource"]].size_bytes,
             "owned raw view range: " + key)
    need(len(model.frame) == 42 and model.frame[-1].opcode == "frame.present", "complete FRAME cutoff")
    return {"owner": table, "version":10, "recipe_ordinals":ordinals, "views": views, "cutoff":len(model.frame)-1,
            "frame_order":[x.opcode for x in model.frame],
            "logical_resource_bytes":sum(x.size_bytes for x in model.resources)}


def mutant(model, case):
    import nw06_retained_layout as abi
    import nw06_retained_shell_wire as shell
    import nw06_retained_dots as dots
    import nwp_package as wire
    sp = next(p for p in model.parameters if p.type == shell.TYPE)
    dp = next(p for p in model.parameters if p.type == dots.TYPE)
    edits = {"shell-owner":(sp,2,999), "shell-fan":(sp,len(sp.value)//4-1,0xffffffff),
             "dots-count":(dp,11,31)}
    if case in edits:
        p,word,value = edits[case]
        raw = bytearray(p.value)
        struct.pack_into("<I",raw,word*4,value)
        model = replace(model,parameters=[replace(x,value=bytes(raw)) if x == p else x for x in model.parameters])
    elif case == "owner-version":
        model = replace(model,parameters=[replace(x,type=abi.V9_TABLE_TYPE) if x.type == abi.V10_TABLE_TYPE else x
                                          for x in model.parameters])
    elif case == "root-slot":
        root = next(r for r in model.root_signatures if r.root_signature_id == shell.ROOT)
        altered = replace(root,bindings=tuple(replace(b,slot=3) if i == 2 else b for i,b in enumerate(root.bindings)))
        model = replace(model,root_signatures=[altered if x == root else x for x in model.root_signatures])
    else:
        commands = list(model.initialization)
        if case == "missing-upload":
            commands = [x for x in commands if not (x.opcode == "init.upload_resource" and
                                                    x.operands[0].value == dp.parameter_id)]
        elif case == "dispatch-count":
            index = next(i for i,x in enumerate(commands) if x.opcode == "init.dispatch" and x.operands[-1].value == 611)
            x = commands[index]
            commands[index] = replace(x,operands=(replace(x.operands[0],value=x.operands[0].value+1),*x.operands[1:]))
        else:
            need(case == "scratch-parity", "closed mutation name")
            index = next(i for i,x in enumerate(commands) if x.opcode == "init.set_descriptor_table" and
                         x.operands[0].value == 2 and x.operands[-1].value == shell.WORK_B)
            x = commands[index]
            commands[index] = replace(x,operands=(*x.operands[:-1],replace(x.operands[-1],value=shell.WORK_A)))
        model = replace(model,initialization=commands)
    # Bypass only the encoder to reseal deliberately malformed copies. Both
    # ordinary decoders and all ownership predicates remain live afterwards.
    derived = wire.derive_capability_requirements(model.resources,model.initialization,model.frame,
                                                  model.shaders,model.root_signatures)
    cap = replace(model.capability,**derived,
        emitted_shader_targets=tuple(sorted({s.target for s in model.shaders})),
        required_init_instructions=tuple(sorted({i.opcode for i in model.initialization})),
        required_frame_instructions=tuple(sorted({i.opcode for i in model.frame})))
    model = replace(model,capability=replace(cap,profile_fingerprint=cap.computed_profile_fingerprint()))
    original = wire.validate_package_model
    try:
        wire.validate_package_model = lambda *_a, **_k: []
        return wire.encode_package(model)
    finally:
        wire.validate_package_model = original


def child(args, *, end, cap, cwd, out, label, expected=0, env=None):
    """Inside an existing owned worker; descendants inherit its group/job."""
    timeout = min(cap, remaining(end,label))
    began = time.monotonic()
    print(f"START theta {label} cap={timeout:.3f}s", flush=True)
    run = subprocess.run([str(x) for x in args],cwd=cwd,env=env,stdin=subprocess.DEVNULL,
                         stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout)
    need(len(run.stdout)+len(run.stderr) <= MIB, "bounded tool diagnostics: " + label)
    record = {"argv":[str(x) for x in args],"returncode":run.returncode,"seconds":time.monotonic()-began,
              "stdout":run.stdout.decode(errors="replace"),"stderr":run.stderr.decode(errors="replace")}
    if out is not None:
        save(Path(out)/(label+".json"),record)
    need(run.returncode == expected,"tool exit: " + label + " " + str(run.returncode))
    remaining(end,label)
    print(f"END theta {label} elapsed={record['seconds']:.3f}s", flush=True)
    return run, record


def structure(out, destination, helper, reader, end, reader_cap):
    import nw03_compiler as compiler
    import nwp_package as wire
    out, destination = Path(out), Path(destination)
    destination.mkdir(parents=True,exist_ok=True)
    source_binding()
    models, generated, roles, receipts = {}, {}, [], {}
    package_ids = {name:identity(out/"packages"/(name+".nwp"),4*MIB) for name in NAMES}
    need(sum(x["bytes"] for x in package_ids.values()) <= 20*MIB, "aggregate package bound")
    with compiler._verified_nw02_executable(Path(helper),Path(helper).parent,expected_hash=identity(helper)["sha256"]):
        for name in NAMES:
            remaining(end,"source/model " + name)
            raw = read(out/"packages"/(name+".nwp"),4*MIB)
            model = wire.decode_package(raw,allow_dev=False)
            need(wire.encode_package(model) == raw, "ordinary Python roundtrip: " + name)
            models[name] = model
            if name in POSITIVES:
                g = model_sources(name,model)
                generated[name] = g
            else:
                donor = reference()["protocol"]["donors"][name]
                parent = models[donor["parent"]]
                ids = donor["shader_ids"]
                need(replace(model,shaders=parent.shaders) == parent, "donor nonshader difference: " + name)
                changed = [s.shader_id for s,p in zip(model.shaders,parent.shaders,strict=True) if s != p]
                need(changed == ids, "donor changed role list")
                for s,p in zip(model.shaders,parent.shaders,strict=True):
                    need(replace(s,blob=p.blob) == p, "donor descriptor change")
                g = [replace(s,generated=replace(s.generated,hlsl=donor_hlsl(name,s.generated.hlsl)))
                     if s.shader_id in ids else s for s in generated[donor["parent"]]]
                need([s.shader_id for s,p in zip(g,generated[donor["parent"]],strict=True)
                      if s.generated.hlsl_sha256 != p.generated.hlsl_sha256] == ids, "donor source negative")
            actual = {x.shader_id:x for x in model.shaders}
            for role in g:
                s, a = role.generated, actual[role.shader_id]
                roles.append({"package":name,"package_sha256":sha(raw),"shader_id":role.shader_id,
                              "root":role.root_signature_id,"hlsl":s.hlsl,"hlsl_sha256":s.hlsl_sha256,
                              "entry_point":s.entry_point,"target":s.target,"thread_group":list(s.thread_group),
                              "family":s.family,"actual_dxil_sha256":sha(a.blob)})
            bound = ownership_views(model,name)
            path = destination/(name+"-roundtrip.nwp")
            _, result = child([reader,out/"packages"/(name+".nwp"),path,"roundtrip"],end=end,cap=reader_cap,
                              cwd=destination,out=destination,label=name+"-reader")
            need(read(path,4*MIB) == raw,"ordinary C++ roundtrip bytes")
            plan = [line.split() for line in result["stdout"].splitlines()]
            persistent = {int(row[0]):row for row in plan}
            for v in bound["views"].values():
                need(v["resource"] in persistent and persistent[v["resource"]][-1] == "0",
                     "INIT persistent raw resource aliasing")
            receipts[name] = {**bound,"package":package_ids[name],"python_cpp_roundtrip":True,
                              "model_sha256":sha(json.dumps(model.to_dict(),sort_keys=True).encode()),
                              "shader_roles":len(g)}
        rejects = {}
        for case in NEGATIVES:
            raw = mutant(models["near"],case)
            try:
                wire.decode_package(raw,allow_dev=False)
            except wire.PackageValidationError as exc:
                diagnostics = exc.diagnostics
                need(any(d.get("code") == "package_retained_schedule" for d in diagnostics),
                     "specific Python retained rejection: " + case)
            else:
                raise ValueError("negative admitted: " + case)
            path = destination/(case+"-negative.nwp")
            path.write_bytes(raw)
            run, result = child([reader,path,destination/(case+"-rejected.nwp"),"roundtrip"],end=end,
                cap=reader_cap,cwd=destination,out=destination,label=case+"-negative-reader",expected=3)
            need(b"package_retained_schedule" in run.stderr,"specific C++ retained rejection: " + case)
            rejects[case] = {"sha256":sha(raw),"python":diagnostics,"cpp":result}
        positive_keys = {(x["hlsl_sha256"],x["entry_point"],x["target"],tuple(x["thread_group"]),x["family"])
                         for x in roles if x["package"] in POSITIVES}
        keys = {(x["hlsl_sha256"],x["entry_point"],x["target"],tuple(x["thread_group"]),x["family"]) for x in roles}
        need(len(roles) == 173 and len(positive_keys) == 43 and len(keys) == 45,"45-key/173-slot contract")
    need(package_ids == {name:identity(out/"packages"/(name+".nwp"),4*MIB) for name in NAMES},
         "original package changed during receiving")
    save(destination/"expected-roles.json",roles)
    save(destination/"structure.json",{"status":"PASS","packages":receipts,"negatives":rejects,
                                      "expected_roles":identity(destination/"expected-roles.json")})
    return receipts


def reference_raw(r, *, mip_bias=2):
    """Expand literal NEW-1 words/events; no current geometry/image generator."""
    mesh = r["mesh"]
    puv = b"".join(struct.pack("<5I",*mesh["scale33"][v]) for fan in mesh["fans"] for v in fan)
    expected = {"shell-position-uv.u32":puv,
                "shell-indices.u32":struct.pack("<2304I",*range(36,2340))}
    for level,suffix in ((2,"a"),(3,"b")):
        raw = bytearray(486*32)
        for i,row in enumerate(mesh["depth"+str(level)]):
            struct.pack_into("<4I",raw,i*16,*row[:3],0)
            struct.pack_into("<4I",raw,(486+i)*16,*row[3:],0,0)
        expected["shell-work-"+suffix+".bin"] = bytes(raw)
    for name in ("asymmetric","authored"):
        d = r["dots"][name]
        argb, side = d["argb_base"],d["side"]
        color = [(argb>>k)&255 for k in (16,8,0,24)]
        base = array("H",[(c<<7)|(c>>1) for c in color]) * (side*side)
        for address,fade,*rgba in d["events"]:
            base[4*address:4*address+4] = array("H",rgba)
        work = [array("H",base),array("H",base)]
        image = bytearray(x>>7 for x in base)
        current, size, target = base,side,0
        while size > 1:
            small = size//2
            nxt = array("H",[0])*(small*small*4)
            for y in range(small):
                for x in range(small):
                    a = 4*(2*x+2*y*size)
                    dest = 4*(x+y*small)
                    for lane in range(4):
                        nxt[dest+lane] = (current[a+lane]+current[a+4+lane]+
                                         current[a+4*size+lane]+current[a+4*size+4+lane]+mip_bias)>>2
            work[target][:len(nxt)] = nxt
            image.extend(x>>7 for x in nxt)
            current,size,target = nxt,small,1-target
        expected[name+"-all-mips.rgba8"] = bytes(image)
        if name == "asymmetric":
            for suffix,data in zip(("a","b"),work,strict=True):
                expected[name+"-work-"+suffix+".bin"] = struct.pack("<"+str(len(data))+"H",*data)
        else:
            for key,offset in (("collision",759045),("untouched",1048575)):
                expected[name+"-"+key+"-wide.bin"] = struct.pack("<4H",*work[1][4*offset:4*offset+4])
    need(set(expected) == set(r["raw"]["files"]),"literal reference file inventory")
    if mip_bias == 2:
        for name,raw in expected.items():
            need({"bytes":len(raw),"sha256":sha(raw)} == r["raw"]["files"][name],
                 "literal reference expansion: " + name)
    return expected


def check_mesh(raw, r, *, outward=False):
    need(len(raw) == 2304*32,"32-byte native vertex ABI")
    expected, seen = r["mesh"]["scale33"],[]
    for fan_index,fan in enumerate(r["mesh"]["fans"]):
        order = (fan[0],fan[2],fan[1]) if outward else fan
        xyz,normals = [],[]
        for corner,alias in enumerate(order):
            at = 32*(3*fan_index+corner)
            words = struct.unpack_from("<8I",raw,at)
            puv = (*words[:3],*words[6:])
            need(list(puv) == expected[alias],"physical-alias position/UV word or fan order")
            x = struct.unpack_from("<8f",raw,at)
            need(all(math.isfinite(v) for v in x),"nonfinite vertex")
            normal = x[3:6]
            length = sum(v*v for v in normal)
            need(.999 <= length <= 1.001,"native normal length")
            xyz.append(x[:3]);normals.append(normal);seen.append(puv)
        a = [xyz[1][i]-xyz[0][i] for i in range(3)]
        b = [xyz[2][i]-xyz[0][i] for i in range(3)]
        cross = [a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]]
        length = math.sqrt(sum(x*x for x in cross))
        need(length > 0,"nondegenerate exact triangle")
        for normal in normals:
            need(sum(normal[i]*cross[i]/length for i in range(3)) >= .999,"normal triangle alignment")
            dot = sum(normal[i]*sum(p[i] for p in xyz)/3 for i in range(3))
            need(dot > 0 if outward else dot < 0,"outward/inward normal ownership")
    return sha(b"".join(struct.pack("<5I",*x) for x in seen))


def frame_pixels(raw):
    need(len(raw) == 128*72*16,"native output byte count")
    values = array("f")
    values.frombytes(raw)
    if sys.byteorder != "little":
        values.byteswap()
    need(all(math.isfinite(x) for x in values),"nonfinite native output")
    need(all(values[i] == 1 for i in range(3,len(values),4)),"exact opaque output alpha")
    for y in (*range(4),*range(68,72)):
        need(all(values[4*(128*y+x)+c] == 0 for x in range(128) for c in range(3)),"black source aperture rows")
    return values


def rgb(values, site):
    at = 4*(site["y"]*128+site["x"])
    return [math.floor(values[at+c]*255+.5) for c in range(3)]


def close_rgb(actual, expected):
    return all(abs(a-e) <= 1 for a,e in zip(actual,expected,strict=True))


def positive_pixels(values, r, name, tick):
    if name == "authored-operands":
        return []
    sites = list(r["sites"]["sites"][str(tick)].values())
    sites += [x for x in r["sites"]["clock_site"] if x["tick"] == tick]
    observed = []
    for site in sites:
        actual = rgb(values,site)
        wanted = site["expected_"+name+"_rgb"]
        need(close_rgb(actual,wanted),"frozen " + name + " pixel at " + str((tick,site["x"],site["y"])))
        observed.append({"tick":tick,"x":site["x"],"y":site["y"],"actual":actual,"expected":wanted})
    return observed


def rejected(action, label):
    try:
        action()
    except ValueError as exc:
        return {"control":label,"rejected":str(exc)}
    raise ValueError("receiver admitted control: " + label)


def check_equal(actual, expected, label):
    need(actual == expected, label)


def allocation_accounting(spec, session, frames):
    initial = session["initialized_allocation_calls"]
    descriptors = session["initialized_descriptor_allocation_calls"]
    need(type(initial) is int and initial >= 0 and type(descriptors) is int and descriptors >= 0,
         "allocation baseline")
    expected, frame_counts = [], []
    for index, (tick, stats) in enumerate(zip(spec["ticks"], frames, strict=True)):
        before = len(expected)
        need(stats["readbacks_before_render"] == before and
             stats["before_render_allocation_calls"] == initial+before and
             stats["after_render_allocation_calls"] == initial+before and
             stats["allocation_calls"] == initial+before+1 and
             stats["before_render_descriptor_allocation_calls"] == descriptors and
             stats["after_render_descriptor_allocation_calls"] == descriptors and
             stats["descriptor_allocation_calls"] == descriptors,
             "zero render allocations and exact output readback allocation")
        frame_counts.append({"tick": tick, "before_render": before,
                             "after_render": before, "after_output": before+1})
        names = ["output"] + (spec["raw_views_after_first_frame"] if index == 0 else [])
        for name in names:
            previous = len(expected)
            expected.append({"name": name, "tick": tick,
                "before_allocation_calls": initial+previous, "after_allocation_calls": initial+previous+1,
                "before_descriptor_allocation_calls": descriptors, "after_descriptor_allocation_calls": descriptors,
                "post_allocation_violation": False})
    need(len(expected) == spec["readback_calls"] and session["readback_allocations"] == expected,
         "exact scheduled per-readback allocation accounting")
    need(session["final_allocation_calls"] == initial+len(expected) and
         session["final_descriptor_allocation_calls"] == descriptors and
         session["final_post_allocation_violation"] is False,
         "final allocation accounting includes all raw views")
    return {"initial": initial, "descriptors": descriptors, "frame_deltas": frame_counts,
            "final_delta": len(expected)}


def raw_receive(out, destination, end):
    out, destination = Path(out),Path(destination)
    r = reference()
    expected = reference_raw(r)
    structure_record = obj(destination/"structure.json")
    stats_rows, pixels, total_bytes, calls = {}, {},0,0
    map_names = {"shell_indices":"shell-indices.u32", "shell_work_a":"shell-work-a.bin",
        "shell_work_b":"shell-work-b.bin", "asymmetric_image":"asymmetric-all-mips.rgba8",
        "asymmetric_work_a":"asymmetric-work-a.bin", "asymmetric_work_b":"asymmetric-work-b.bin",
        "authored_image":"authored-all-mips.rgba8", "authored_collision":"authored-collision-wide.bin",
        "authored_untouched":"authored-untouched-wide.bin"}
    for spec in r["protocol"]["packages"]:
        remaining(end,"raw " + spec["name"])
        name,work = spec["name"],out/"capture"/spec["name"]
        session = obj(work/"session.json")
        package = structure_record["packages"][name]
        need(session["package_sha256"] == package["package"]["sha256"] and session["name"] == name and
             session["ticks"] == spec["ticks"] and session["cutoff"] == package["cutoff"],"session source/package/phase identity")
        need(session["first_exit"] == 0 and session["shutdown_exit"] == 0 and
             session["initializations"] == 1 and session["shutdowns"] == 1 and
             session["rendered"] == len(spec["ticks"]) and session["bytes"] == spec["total_readback_bytes"] and
             session["readbacks"] == spec["readback_calls"],"exact successful session lifetime")
        need(session["work_end"] < session["cleanup_end"] and session["cleanup_end"] == session["work_end"]+20 and
             session["finished"] < session["cleanup_end"],"distinct session retirement deadline")
        frame_stats = [obj(work/(str(tick)+".json")) for tick in spec["ticks"]]
        allocations = allocation_accounting(spec, session, frame_stats)
        rows = []
        for index,tick in enumerate(spec["ticks"]):
            raw = read(work/(str(tick)+".rgba32f"),128*72*16)
            stats = frame_stats[index]
            need(stats["name"] == name and stats["package_sha256"] == package["package"]["sha256"] and
                 stats["tick"] == tick and stats["last_tick"] == tick and stats["rendered"] == index+1 and
                 stats["frame_order"] == package["frame_order"] and stats["output_sha256"] == sha(raw),
                 "raw output package/tick/complete FRAME binding")
            need(stats["validation"] and stats["diagnostics"] == [] and stats["queried"] and
                 stats["software_adapter"] and stats["vendor_id"] == stats["warp_vendor_id"] and
                 stats["device_id"] == stats["warp_device_id"] and stats["driver_version"] and
                 stats["feature_level_queried"] and stats["shader_model_queried"],"actual validation/WARP/driver evidence")
            expected_luid = f'{stats["enumerated_warp_luid_high"]&0xffffffff:08X}:{stats["enumerated_warp_luid_low"]:08X}'
            actual_luids = re.findall(rb"NODEWERK_SELECTED_ADAPTER_LUID=([0-9A-F]{8}:[0-9A-F]{8})",
                                     read(out/"logs"/(name+"-capture.log"),MIB))
            need(actual_luids == [expected_luid.encode()],"actual selected WARP LUID differs from enumerated identity")
            need(not stats["post_allocation_violation"] and stats["engine_resource_bytes"] <= 64*MIB,
                 "post-INIT engine allocation invariant")
            values = frame_pixels(raw)
            pixels[name,tick] = values
            if name in POSITIVES:
                rows.extend(positive_pixels(values,r,name,tick))
            else:
                expected_parent = r["protocol"]["donors"][name]["parent"]
                rejected(lambda:positive_pixels(values,r,expected_parent,tick),name+"-common-positive")
                for site in r["sites"]["sites"]["0"].values():
                    wanted = site["wrong_depth_rgb"] if name == "bad-depth" else site["outward_rgb"]
                    need(close_rgb(rgb(values,site),wanted),"declared actual donor pixel: " + name)
            total_bytes += len(raw);calls += 1
        for key in spec["raw_views_after_first_frame"]:
            raw = read(work/(key+".bin"))
            view = package["views"][key]
            need(len(raw) == view["length"],"actual raw view length")
            if key == "shell_vertices":
                check_mesh(raw,r,outward=name == "outward")
            else:
                check_equal(raw,expected[map_names[key]],"raw literal words: " + key)
            total_bytes += len(raw);calls += 1
        stats_rows[name] = {"pixels":rows,"session":session,"readbacks":spec["readback_calls"],
                           "allocation_accounting":allocations}
    need(calls == 26 and total_bytes == 7230988,"exact raw matrix count/bytes")
    controls = []
    actual = read(out/"capture/near/shell_vertices.bin")
    welded = bytearray(actual)
    changes = 0
    for fi,fan in enumerate(r["mesh"]["fans"]):
        for ci,alias in enumerate(fan):
            first = r["mesh"]["first"][alias]
            if r["mesh"]["scale33"][alias][:3] != r["mesh"]["scale33"][first][:3]:
                struct.pack_into("<3I",welded,(3*fi+ci)*32,*r["mesh"]["scale33"][first][:3]);changes += 1
    need(changes > 0,"physical-alias weld negative is discriminating")
    controls.append(rejected(lambda:check_mesh(bytes(welded),r),"First-welded-positions"))
    uv = bytearray(actual);uv[24] ^= 1
    controls.append(rejected(lambda:check_mesh(bytes(uv),r),"UV-word"))
    fan = bytearray(actual);fan[32:64],fan[64:96] = actual[64:96],actual[32:64]
    controls.append(rejected(lambda:check_mesh(bytes(fan),r),"fan-order"))
    early = next(row for row in r["dots"]["authored"]["events"] if row[0] == 759045)
    controls.append(rejected(lambda:check_equal(struct.pack("<4H",*early[2:]),
        read(out/"capture/authored-operands/authored_collision.bin"),"literal last writer"),"earlier-collision-writer"))
    image = read(out/"capture/near/asymmetric_image.bin")
    swapped = bytearray(image)
    for i in range(0,len(swapped),4):swapped[i],swapped[i+2] = swapped[i+2],swapped[i]
    controls.append(rejected(lambda:check_equal(bytes(swapped),image,"packed RGBA channels"),"packed-channel-swap"))
    floor = reference_raw(r,mip_bias=0)
    choices = [(key,floor["asymmetric-work-"+key[-1]+".bin"]) for key in ("asymmetric_work_a","asymmetric_work_b")]
    key,rounded = next((key,data) for key,data in choices if data != read(out/"capture/near"/(key+".bin")))
    controls.append(rejected(lambda:check_equal(rounded,read(out/"capture/near"/(key+".bin")),
        "wide mip sum without the source +2 rounding"),"mip-rounding"))
    controls.append(rejected(lambda:positive_pixels(pixels["near",0],r,"near",4095),"stale-phase-or-package"))
    need({x["control"] for x in controls} == set(r["protocol"]["raw_receiver_controls"]),"raw control inventory")
    remaining(end,"raw receipt")
    save(destination/"raw.json",{"status":"PASS","bytes":total_bytes,"readbacks":calls,
        "sessions":stats_rows,"controls":controls,"reference_sha256":REFERENCE_SHA,
        "scope":r["protocol"]["scopes"]})


CAPTURE_CPP = r'''
// Disposable main: ordinary PackagePlayer, no CPU geometry/image upload.
#include "player/package_player.h"
#include "package/nwp_format.h"
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <ctime>
#include <fstream>
#include <iomanip>
#include <iterator>
#include <sstream>
#include <string>
#include <vector>
#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <dxgi1_4.h>
#include <psapi.h>
#endif
using nw::player::ExitCode;
using nw::player::PackagePlayer;
using nw::player::PlayerAllocationStats;
static double now() {
#ifdef _WIN32
    LARGE_INTEGER q{},f{}; QueryPerformanceCounter(&q); QueryPerformanceFrequency(&f);
    return static_cast<double>(q.QuadPart)/static_cast<double>(f.QuadPart);
#else
    return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count();
#endif
}
static double cpu_seconds() {
#ifdef _WIN32
    FILETIME created{},exited{},kernel{},user{};
    if(!GetProcessTimes(GetCurrentProcess(),&created,&exited,&kernel,&user))return -1;
    const auto value=[](FILETIME t){return (static_cast<std::uint64_t>(t.dwHighDateTime)<<32)|t.dwLowDateTime;};
    return static_cast<double>(value(kernel)+value(user))/10000000.0;
#else
    return static_cast<double>(std::clock())/CLOCKS_PER_SEC;
#endif
}
static std::uint64_t peak_rss() {
#ifdef _WIN32
    PROCESS_MEMORY_COUNTERS memory{};memory.cb=sizeof(memory);
    if(K32GetProcessMemoryInfo(GetCurrentProcess(),&memory,sizeof(memory)))return memory.PeakWorkingSetSize;
#endif
    return 0;
}
static std::string quoted(const std::string& x) {
    std::ostringstream s; s << '"';
    for (unsigned char c : x) {
        if(c=='"'||c=='\\')s << '\\' << static_cast<char>(c);
        else if(c<32)s << "\\u" << std::hex << std::setw(4) << std::setfill('0') << unsigned(c) << std::dec;
        else s << static_cast<char>(c);
    }
    s << '"'; return s.str();
}
static bool write(const std::string& path, const std::string& s) {
    std::ofstream f(path,std::ios::binary);f.write(s.data(),static_cast<std::streamsize>(s.size()));f.flush();return f.good();
}
static bool write(const std::string& path, const std::vector<std::uint8_t>& s) {
    std::ofstream f(path,std::ios::binary);f.write(reinterpret_cast<const char*>(s.data()),static_cast<std::streamsize>(s.size()));f.flush();return f.good();
}
static void journal(const std::string& stage) { std::printf("BOUNDARY theta %.9f %s\n",now(),stage.c_str());std::fflush(stdout); }
struct Warp { bool ok=false,software=false;std::uint32_t vendor=0,device=0,low=0;std::int32_t high=0; };
static Warp warp_identity() {
    Warp w;
#ifdef _WIN32
    IDXGIFactory4* factory=nullptr;IDXGIAdapter1* adapter=nullptr;DXGI_ADAPTER_DESC1 d{};
    if(SUCCEEDED(CreateDXGIFactory2(0,IID_PPV_ARGS(&factory)))) {
        if(SUCCEEDED(factory->EnumWarpAdapter(IID_PPV_ARGS(&adapter)))) {
            if(SUCCEEDED(adapter->GetDesc1(&d))) {
                w={true,(d.Flags&DXGI_ADAPTER_FLAG_SOFTWARE)!=0,d.VendorId,d.DeviceId,d.AdapterLuid.LowPart,d.AdapterLuid.HighPart};
            }
            adapter->Release();
        }
        factory->Release();
    }
#endif
    return w;
}
struct View { const char* name;std::uint32_t id;std::uint64_t offset,length; };
static const View views[] = {
@VIEWS@
};
static std::vector<unsigned> selected(const std::string& name) {
@SELECT_VIEWS@
    return {};
}
static std::vector<std::uint64_t> ticks_for(const std::string& name) {
    if(name=="near"||name=="open")return {0,2048,4095};
    if(name=="bad-depth"||name=="outward"||name=="authored-operands")return {0};
    return {};
}
static std::string readback_allocation(const PackagePlayer& p,const char* name,std::uint64_t tick,
                                      const PlayerAllocationStats& before) {
    const auto& after=p.allocation_stats();std::ostringstream s;s<<std::boolalpha;
    s<<"{\"name\":"<<quoted(name)<<",\"tick\":"<<tick
     <<",\"before_allocation_calls\":"<<before.allocation_calls<<",\"after_allocation_calls\":"<<after.allocation_calls
     <<",\"before_descriptor_allocation_calls\":"<<before.descriptor_allocation_calls
     <<",\"after_descriptor_allocation_calls\":"<<after.descriptor_allocation_calls
     <<",\"post_allocation_violation\":"<<after.post_initialization_allocation_violation<<'}';
    return s.str();
}
static std::string stats(const PackagePlayer& p,const Warp& w,const std::string& name,
                         const std::string& hash,std::uint64_t tick,const std::string& output,
                         const PlayerAllocationStats& before,const PlayerAllocationStats& after,
                         std::uint64_t readbacks_before) {
    const auto& a=p.allocation_stats();const auto& c=p.queried_capabilities();
    std::ostringstream s;s << std::boolalpha << std::setprecision(17);
    s << "{\"name\":" << quoted(name) << ",\"package_sha256\":" << quoted(hash)
      << ",\"tick\":" << tick << ",\"last_tick\":" << p.last_tick()
      << ",\"rendered\":" << p.frames_rendered() << ",\"output_sha256\":" << quoted(output)
      << ",\"validation\":" << p.validation_enabled() << ",\"diagnostics\":" << p.diagnostics_json()
      << ",\"queried\":" << c.queried << ",\"software_adapter\":" << w.software
      << ",\"vendor_id\":" << c.vendor_id << ",\"device_id\":" << c.device_id
      << ",\"warp_vendor_id\":" << w.vendor << ",\"warp_device_id\":" << w.device
      << ",\"enumerated_warp_luid_low\":" << w.low << ",\"enumerated_warp_luid_high\":" << w.high
      << ",\"adapter_description\":" << quoted(c.adapter_description)
      << ",\"driver_version\":" << quoted(c.driver_version) << ",\"wddm\":" << quoted(c.wddm_version_text)
      << ",\"windows_build\":" << c.windows_build_number << ",\"max_feature_level\":" << c.max_feature_level
      << ",\"max_shader_model\":" << c.max_shader_model << ",\"feature_level_queried\":" << c.feature_level_queried
      << ",\"shader_model_queried\":" << c.shader_model_queried << ",\"post_allocation_violation\":" << a.post_initialization_allocation_violation
      << ",\"engine_resource_bytes\":" << a.engine_resource_bytes << ",\"engine_cumulative_resource_bytes\":" << a.engine_cumulative_resource_bytes
      << ",\"engine_upload_bytes\":" << a.engine_upload_bytes << ",\"descriptor_count\":" << a.engine_descriptor_count
      << ",\"heap_count\":" << a.engine_heap_count << ",\"package_plan_bytes\":" << a.package_plan_bytes
      << ",\"allocation_calls\":" << a.allocation_calls << ",\"descriptor_allocation_calls\":" << a.descriptor_allocation_calls
      << ",\"before_render_allocation_calls\":" << before.allocation_calls
      << ",\"after_render_allocation_calls\":" << after.allocation_calls
      << ",\"before_render_descriptor_allocation_calls\":" << before.descriptor_allocation_calls
      << ",\"after_render_descriptor_allocation_calls\":" << after.descriptor_allocation_calls
      << ",\"readbacks_before_render\":" << readbacks_before
      << ",\"upload_reuse_waits\":" << a.upload_reuse_waits << ",\"frame_order\":[";
    bool comma=false;for(const auto& op:p.last_frame_instruction_order()){if(comma)s<<',';comma=true;s<<quoted(op);}s<<"],\"placements\":[";
    comma=false;for(const auto& v:p.resource_plan().placements){if(comma)s<<',';comma=true;
        s<<"{\"id\":"<<v.descriptor.resource_id<<",\"size\":"<<v.descriptor.size_bytes<<",\"allocation\":"<<v.allocation_size_bytes
         <<",\"alignment\":"<<v.allocation_alignment<<",\"heap_offset\":"<<v.heap_offset_bytes
         <<",\"aliased\":"<<v.aliased<<",\"frame_slot\":"<<v.frame_slot_instance<<'}';}
    s<<"]}";return s.str();
}
int main(int argc,char** argv) {
    if(argc!=7)return 2;
    const std::string name=argv[1],path=argv[2],out=argv[3],expected=argv[4];
    const auto ticks=ticks_for(name);if(ticks.empty())return 2;
    const double work_end=std::strtod(argv[5],nullptr),cleanup_end=std::strtod(argv[6],nullptr);
    if(!std::isfinite(work_end)||cleanup_end!=work_end+20.0||now()>=work_end)return 2;
    std::ifstream input(path,std::ios::binary|std::ios::ate);const auto size=input.tellg();
    if(!input.good()||size<=0||size>4*1024*1024)return 3;
    input.seekg(0);
    const std::vector<std::uint8_t> bytes((std::istreambuf_iterator<char>(input)),{});
    const auto hash=nw::package::Sha256Hex(bytes);if(hash!=expected)return 3;
    nw::package::Package package;std::vector<nw::package::Diagnostic> diagnostics;
    if(!nw::package::DecodePackage(bytes.data(),bytes.size(),package,diagnostics))return 3;
    if(package.frame.size()!=42||package.frame.back().opcode!="frame.present")return 3;
    const auto cutoff=static_cast<std::uint32_t>(package.frame.size()-1);
    const auto warp=warp_identity();if(!warp.ok||!warp.software)return 4;
#ifdef _WIN32
    char selected_luid[32]{};
    std::snprintf(selected_luid,sizeof(selected_luid),"%08lX:%08lX",
                  static_cast<unsigned long>(static_cast<std::uint32_t>(warp.high)),static_cast<unsigned long>(warp.low));
    if(!SetEnvironmentVariableA("NODEWERK_ADAPTER_LUID",selected_luid))return 4;
#endif
    nw::player::PlayerConfig config;config.width=128;config.height=72;config.frames_in_flight=2;
    config.create_window=false;config.visible_window=false;config.headless=true;config.enable_validation=true;
    config.allow_software_adapter=true;config.diagnostic_software_adapter_only=true;
    config.diagnostic_dispatch_cutoff=cutoff;config.wait_for_gpu_each_frame=true;config.memory_budget_bytes=64*1024*1024;
    PackagePlayer player(config);int first=0;std::string cause;double first_observed=0;
    std::uint64_t total=0,calls=0,init_allocations=0,init_descriptors=0;
    std::vector<std::string> readback_allocations;
    auto failure=[&](int code,const std::string& why){if(first==0){first=code?code:70;cause=why;first_observed=now();
        std::ostringstream fault;fault<<std::setprecision(17)<<"{\"name\":"<<quoted(name)
          <<",\"package_sha256\":"<<quoted(hash)<<",\"stage\":"<<quoted(why)<<",\"exit\":"<<first
          <<",\"observed\":"<<first_observed<<",\"diagnostics\":"<<player.diagnostics_json()<<'}';
        write(out+"/first-cause.json",fault.str());journal("FAIL "+why);}};
    auto boundary=[&](const std::string& stage){journal(stage);if(now()>=work_end){failure(70,"work deadline "+stage);return false;}return first==0;};
    auto allocation_boundary=[&](std::uint64_t readbacks,const std::string& stage){
        const auto& a=player.allocation_stats();
        if(a.allocation_calls!=init_allocations+readbacks||a.descriptor_allocation_calls!=init_descriptors||
           a.post_initialization_allocation_violation){failure(75,"unexpected allocation "+stage);return false;}
        return true;
    };
    if(boundary("initialize begin")) {
        const auto code=player.initialize(bytes.data(),bytes.size());journal("initialize end");
        if(code!=ExitCode::Success)failure(static_cast<int>(code),"initialize");
        boundary("initialize observed");
    }
    init_allocations=player.allocation_stats().allocation_calls;init_descriptors=player.allocation_stats().descriptor_allocation_calls;
    if(first==0&&(!player.queried_capabilities().queried||player.queried_capabilities().vendor_id!=warp.vendor||
       player.queried_capabilities().device_id!=warp.device))failure(71,"forced WARP identity");
    for(const auto tick:ticks) {
        if(!boundary("render begin "+std::to_string(tick)))break;
        const auto before_render=player.allocation_stats();const auto calls_before=calls;
        if(!allocation_boundary(calls,"before render"))break;
        const auto code=player.renderAtTick(tick);journal("render end "+std::to_string(tick));
        const auto after_render=player.allocation_stats();
        if(code!=ExitCode::Success){failure(static_cast<int>(code),"render "+std::to_string(tick));break;}
        if(!allocation_boundary(calls,"after render"))break;
        if(!boundary("output readback begin"))break;
        const auto before_output=player.allocation_stats();
        std::vector<std::uint8_t> raw;const auto readcode=player.readbackPresentedOutput(&raw);journal("output readback end");
        if(readcode!=ExitCode::Success){failure(static_cast<int>(readcode),"output readback");break;}
        readback_allocations.push_back(readback_allocation(player,"output",tick,before_output));++calls;
        if(!allocation_boundary(calls,"output readback"))break;
        if(!boundary("output observed"))break;
        if(raw.size()!=128*72*16||!write(out+"/"+std::to_string(tick)+".rgba32f",raw)){failure(72,"output write/length");break;}
        total+=raw.size();
        if(!write(out+"/"+std::to_string(tick)+".json",stats(player,warp,name,hash,tick,nw::package::Sha256Hex(raw),
                  before_render,after_render,calls_before))){failure(72,"frame receipt");break;}
        if(tick==ticks.front())for(const auto selected_index:selected(name)) {
            const auto v=views[selected_index];bool owned=false;
            for(const auto& p:player.resource_plan().placements)if(p.descriptor.resource_id==v.id&&p.frame_slot_instance==0&&
                !p.aliased&&v.offset<=p.descriptor.size_bytes&&v.length<=p.descriptor.size_bytes-v.offset)owned=true;
            if(!owned){failure(73,"raw resource range/alias");break;}
            if(!boundary(std::string("buffer readback begin ")+v.name))break;
            const auto before_buffer=player.allocation_stats();
            raw.clear();const auto c=player.readbackDiagnosticBuffer(v.id,v.offset,v.length,&raw);journal(std::string("buffer readback end ")+v.name);
            if(c!=ExitCode::Success){failure(static_cast<int>(c),std::string("buffer readback ")+v.name);break;}
            readback_allocations.push_back(readback_allocation(player,v.name,tick,before_buffer));++calls;
            if(!allocation_boundary(calls,std::string("buffer readback ")+v.name))break;
            if(!boundary("buffer observed"))break;
            if(raw.size()!=v.length||!write(out+"/"+v.name+".bin",raw)){failure(72,"buffer write/length");break;}
            total+=raw.size();
        }
        if(first!=0)break;
    }
    const auto rendered=player.frames_rendered();const auto final_allocations=player.allocation_stats();journal("shutdown begin");
    const auto shutdown=player.shutdown();const auto finished=now();journal("shutdown end");
    if(shutdown!=ExitCode::Success)failure(static_cast<int>(shutdown),"shutdown");
    const auto effective_cleanup=first_observed>0?std::min(cleanup_end,first_observed+20):cleanup_end;
    if(finished>=effective_cleanup)failure(74,"cleanup deadline");
    std::ostringstream s;s<<std::boolalpha<<std::setprecision(17)<<"{\"name\":"<<quoted(name)<<",\"package_sha256\":"<<quoted(hash)
      <<",\"first_exit\":"<<first<<",\"first_cause\":"<<quoted(cause)<<",\"shutdown_exit\":"<<static_cast<int>(shutdown)
      <<",\"initializations\":"<<player.initialization_count()<<",\"shutdowns\":"<<player.shutdown_count()
      <<",\"initialized_allocation_calls\":"<<init_allocations<<",\"initialized_descriptor_allocation_calls\":"<<init_descriptors
      <<",\"final_allocation_calls\":"<<final_allocations.allocation_calls
      <<",\"final_descriptor_allocation_calls\":"<<final_allocations.descriptor_allocation_calls
      <<",\"final_post_allocation_violation\":"<<final_allocations.post_initialization_allocation_violation
      <<",\"rendered\":"<<rendered<<",\"cutoff\":"<<cutoff<<",\"bytes\":"<<total<<",\"readbacks\":"<<calls
      <<",\"process_cpu_seconds\":"<<cpu_seconds()<<",\"peak_working_set_bytes\":"<<peak_rss()
      <<",\"work_end\":"<<work_end<<",\"cleanup_end\":"<<cleanup_end<<",\"finished\":"<<finished<<",\"readback_allocations\":[";
    for(std::size_t i=0;i<readback_allocations.size();++i){if(i)s<<',';s<<readback_allocations[i];}s<<"],\"ticks\":[";
    for(std::size_t i=0;i<ticks.size();++i){if(i)s<<',';s<<ticks[i];}s<<"]}";
    if(!write(out+"/session.json",s.str())&&first==0)first=72;
    return first;
}
'''


def capture_source():
    r = reference()
    names = list(r["raw"]["views"])
    views = [f'    {{"{k}",{v["resource"]}u,{v["offset"]}ull,{v["length"]}ull}},'
             for k,v in r["raw"]["views"].items()]
    choose = []
    for spec in r["protocol"]["packages"]:
        indexes = ",".join(str(names.index(k))+"u" for k in spec["raw_views_after_first_frame"])
        choose.append(f'    if(name=="{spec["name"]}")return {{{indexes}}};')
    return CAPTURE_CPP.replace("@VIEWS@","\n".join(views)).replace("@SELECT_VIEWS@","\n".join(choose))


def build_files(scratch):
    scratch = Path(scratch)
    scratch.mkdir(parents=True,exist_ok=True)
    cpp, targets, hook = (scratch/x for x in ("capture.cpp","targets.cmake","hook.cmake"))
    cpp.write_text(capture_source(),encoding="utf-8",newline="\n")
    targets.write_text(f'''add_executable(theta_capture "{cpp.as_posix()}")
add_executable(theta_reader "{(ROOT/'tests/nw06_raster_package_contract.cpp').as_posix()}")
foreach(t IN ITEMS theta_capture theta_reader)
  target_link_libraries(${{t}} PRIVATE nw_player_bootstrap nw_package_player_diagnostic)
  if(WIN32)
    target_link_libraries(${{t}} PRIVATE gdi32)
  endif()
  nw_apply_player_profile(${{t}})
endforeach()
''',encoding="utf-8",newline="\n")
    # Included immediately after project(); defer the two small targets until
    # the stock root has defined its Common libraries/functions.
    hook.write_text(f'''if(PROJECT_NAME STREQUAL "nodewerk")
  cmake_language(DEFER DIRECTORY "${{CMAKE_SOURCE_DIR}}" CALL include "{targets.as_posix()}")
endif()
''',encoding="utf-8",newline="\n")
    return cpp,targets,hook


@contextmanager
def compile_journal(out, name):
    import nw03_compiler as compiler
    original, rows = compiler._run_dxc,[]
    def recorded(dxc_bin,hlsl_path,output_path,**options):
        began = time.monotonic()
        hlsl = read(hlsl_path)
        row = {"hlsl_sha256":sha(hlsl),"hlsl_bytes":len(hlsl),
               "dxc":str(dxc_bin),"target":options["target"],"entry":options["entry_point"],
               "optimization":options["optimization"],"source":Path(hlsl_path).name,
               "output":Path(output_path).name,"cwd":str(options.get("working_directory")),
               "flags":["-HV","2021","-"+options["optimization"],"-Qstrip_reflect","-Qstrip_debug"]}
        rows.append(row)
        save(Path(out)/"compiles"/(name+".json"),rows)
        result = original(dxc_bin,hlsl_path,output_path,**options)
        row.update(seconds=time.monotonic()-began,exit=result.returncode,stdout=result.stdout,stderr=result.stderr)
        if Path(output_path).is_file():row["dxil"] = identity(output_path)
        save(Path(out)/"compiles"/(name+".json"),rows)
        return result
    compiler._run_dxc = recorded
    try:
        yield rows
    finally:
        compiler._run_dxc = original


def export_worker(out, scratch, name, helper, dxc, end):
    import nw03_compiler as compiler
    import nwp_package as wire
    out,scratch = Path(out),Path(scratch)
    need(sys.platform == "win32" and name in NAMES,"closed Windows package producer")
    remaining(end,"export admission")
    (out/"packages").mkdir(exist_ok=True)
    (out/"reports").mkdir(exist_ok=True)
    with compiler._verified_nw02_executable(Path(helper),Path(helper).parent,expected_hash=identity(helper)["sha256"]):
        with compile_journal(out,name) as compiles:
            if name in POSITIVES:
                compiler.compile_package(out/"sources"/(name+".nwgraph"),out/"packages"/(name+".nwp"),
                    report_path=out/"reports"/(name+".json"),cache_dir=scratch/(name+"-cache"),
                    dxc_executable=str(dxc),allow_unpinned_dxc=False,allow_test_payloads=False)
                need(len(compiles) == (38 if name == "authored-operands" else 30),"ordinary local compile count")
            else:
                donor = reference()["protocol"]["donors"][name]
                raw = read(out/"packages"/(donor["parent"]+".nwp"),4*MIB)
                model = wire.decode_package(raw,allow_dev=False)
                _,_,_,roles = generated_sources(donor["parent"])
                selected = [s for s in roles if s.shader_id in donor["shader_ids"]]
                changed = [replace(s.generated,hlsl=donor_hlsl(name,s.generated.hlsl)) for s in selected]
                need(len({s.hlsl_sha256 for s in changed}) == 1,"one donor semantic compile")
                compiled = compiler.compile_generated_shader(changed[0],scratch/(name+".dxil"),
                    dxc_executable=str(dxc),allow_unpinned_dxc=False,allow_test_payloads=False)
                need(len(compiles) == 1,"one donor compiler invocation")
                mutant_model = replace(model,shaders=[replace(s,blob=compiled["blob"])
                    if s.shader_id in donor["shader_ids"] else s for s in model.shaders])
                data = wire.encode_package(mutant_model)
                need(wire.decode_package(data,allow_dev=False) == mutant_model,"donor ordinary grammar")
                (out/"packages"/(name+".nwp")).write_bytes(data)
                save(out/"reports"/(name+".json"),{"parent_sha256":sha(raw),"source_rejected_ids":donor["shader_ids"],
                     "hlsl_sha256":changed[0].hlsl_sha256,"actual_dxil_sha256":sha(compiled["blob"]),
                     "dxc_flags":compiled["dxc_flags"],"dxc_version":compiled["measured_dxc_version"]})
    remaining(end,"export completion")
    need(identity(out/"packages"/(name+".nwp"),4*MIB)["bytes"] > 0,"ordinary package output")


def windows_setup_info(out, end):
    import focused_native_setup as setup
    import common_reader_transfer
    out = Path(out)
    context = setup.focused_context(SELECTOR)
    need(context["repository"] == "Bateriusz/nodewerk" and str(context["pr_number"]) == "272" and
         context["source_ref"] == "refs/heads/work/nw43-grid-shell-source", "exact focused PR identity")
    need(json.loads(os.environ["FOCUSED_TESTS_JSON"]) == [SELECTOR],"single reviewed selector")
    save(out/"source-binding.json",source_binding())
    save(out/"context.json",context)
    sources(out)
    bootstrap = Path(os.environ["RUNNER_TEMP"])/"nw01-bootstrap-provenance.json"
    dxc = shutil.which("dxc.exe")
    need(dxc is not None,"existing pinned DXC")
    setup.native._command_deadline = end
    tools = setup.native.toolchain(ROOT,bootstrap,Path(dxc),context["source_sha"])
    save(out/"toolchain.json",tools)
    shutil.copyfile(bootstrap,out/"bootstrap-provenance.json")
    tracked = setup.tracked_inputs(PATHS)
    raw_sources = {name:sha(read(ROOT/name)) for name in tracked}
    save(out/"source-files.json",raw_sources)
    save(out/"source-objects.json",common_reader_transfer.source_objects(raw_sources))
    remaining(end,"setup information")


def copy_build(out, scratch, end):
    import dependency_check
    out,scratch = Path(out),Path(scratch)
    runtime = scratch/"runtime"
    tools = obj(out/"toolchain.json")
    files = list((runtime/"CMakeFiles").glob("*/CMakeCXXCompiler.cmake"))
    need(len(files) == 1,"exact configured C++ compiler")
    text = files[0].read_text(encoding="utf-8")
    compiler = re.findall(r'^set\(CMAKE_CXX_COMPILER "([^";]+)"\)$',text,re.M)
    need(len(compiler) == 1 and Path(compiler[0]).resolve() == Path(tools["files"]["clang-cl.exe"]["path"]).resolve(),
         "build used actual pinned compiler")
    cache = (runtime/"CMakeCache.txt").read_text(encoding="utf-8")
    for key,value in {"CMAKE_BUILD_TYPE":"Debug","NW_BUILD_PROFILE":"dev","NW_ENABLE_DLSS":"OFF",
                      "NW05_FROZEN_EMBEDDED_SPECIALIZATION":"OFF"}.items():
        need(re.search(r"^"+key+r":[^=\n]+="+value+"$",cache,re.M),"Common build profile: " + key)
    build = out/"build";build.mkdir(exist_ok=True)
    for source,name in ((runtime/"CMakeCache.txt","CMakeCache.txt"),(files[0],"CMakeCXXCompiler.cmake"),
                        (runtime/"compile_commands.json","compile_commands.json"),
                        (scratch/"capture.cpp","capture.cpp"),(scratch/"targets.cmake","targets.cmake"),
                        (scratch/"hook.cmake","hook.cmake")):
        shutil.copyfile(source,build/name)
    headers = sorted((runtime/"shaders/generated").glob("*.h"))
    need(len(headers) == 11,"eleven stock bootstrap headers")
    for path in headers:shutil.copyfile(path,build/path.name)
    binaries = {}
    for name in ("theta_capture.exe","theta_reader.exe"):
        raw = read(runtime/name)
        pe = dependency_check.parse_pe64_sections_and_imports(raw)
        imports = {dll.lower() for dll in (*pe["imports_by_dll"],*pe["delay_imports_by_dll"])}
        need(not any("dxcompiler" in x or "dxil.dll" == x or "d3dcompiler" in x or "slang" in x for x in imports),
             "no runtime shader compiler dependency")
        shutil.copyfile(runtime/name,build/name)
        binaries[name] = {"identity":identity(build/name),"pe":pe}
    save(build/"receipt.json",{"source":obj(out/"source-binding.json"),"binaries":binaries,
        "headers":{x.name:identity(x) for x in headers},"helper":identity(runtime/"nw_graph_cli.exe"),
        "generated_source":identity(scratch/"capture.cpp"),"toolchain":identity(out/"toolchain.json"),
        "offline_shader_compiles":11})
    remaining(end,"build custody")


def artifact_bounds(out):
    files = sorted(Path(out).rglob("*"))
    need(all(not p.is_symlink() for p in files),"artifact symlink")
    files = [p for p in files if p.is_file()]
    need(len(files) <= 381,"artifact file count including focused receipts")
    sizes = [p.stat().st_size for p in files]
    need(max(sizes,default=0) <= 16*MIB and sum(sizes) <= 63*MIB,"artifact size ceiling")
    need(sum(p.stat().st_size for p in files if p.suffix == ".log") <= 8*MIB,"artifact logs ceiling")
    return {"files":len(files),"bytes":sum(sizes)}


def native_fault_windows(observed, planned):
    need(math.isfinite(observed),"finite native failure clock")
    return {"child_cleanup_end":min(planned["child_cleanup_end"],observed+20),
            "parent_normal_end":min(planned["parent_normal_end"],observed+22),
            "forced_retirement_end":min(planned["forced_retirement_end"],observed+30)}


def observe_native_fault(out, name, family, label, expected_hash, started, *, clock=time.monotonic):
    """The trusted capture flushes this attempt/package tuple before its FAIL marker."""
    out = Path(out)
    fault = obj(out/"capture"/name/"first-cause.json",MIB)
    now = clock()
    need(fault["name"] == name and fault["package_sha256"] == expected_hash and
         type(fault["exit"]) is int and fault["exit"] != 0 and
         started <= fault["observed"] <= now and isinstance(fault["diagnostics"],list),
         "authenticated native first-cause signal")
    windows = native_fault_windows(fault["observed"],obj(out/"capture"/name/"deadlines.json"))
    # This failed attempt is retired immediately by the existing Job owner.
    # Its eight-second forced-retirement reserve is inside the R1 maxima; the
    # original late successful-session deadline does not delay cancellation.
    need(now+8 <= windows["forced_retirement_end"],"native fault retirement reserve")
    publish_first_cause(out,{"stage":"native capture","native":fault,
        "observed_by_parent":now,"fault_relative_maxima":windows,"stock_job_retirement_end":now+8})
    family.fail(label,"native-first-cause",fault["stage"]+"; actual exit="+str(fault["exit"]))


def owned_command(owner, family, out, label, args, *, end, cap, slots, phase="build", native_capture=None):
    import runner_budget as budget
    started = time.monotonic()
    limit = min(cap,remaining(end,label))
    log = Path(out)/"logs"/(label+".log");log.parent.mkdir(exist_ok=True)
    size, marker, signalled = 0,b"",False
    with log.open("wb") as stream:
        def emit(data):
            nonlocal size,marker,signalled
            data = data if isinstance(data,bytes) else str(data).encode()
            if size < MIB:stream.write(data[:MIB-size]);stream.flush()
            size += len(data)
            text = data[-2048:].decode(errors="replace").rstrip()
            if text:print(text,flush=True)
            if native_capture is not None and not signalled:
                marker = (marker+data)[-8192:]
                if re.search(rb"BOUNDARY theta [0-9.]+ FAIL [^\r\n]+[\r\n]",marker):
                    signalled = True
                    try:
                        name,expected_hash = native_capture
                        observe_native_fault(out,name,family,label,expected_hash,started)
                    except BaseException as exc:
                        first_cause(out,"invalid native fault signal",exc)
                        family.fail(label,"native-fault-signal",str(exc))
        try:
            with heartbeat(label):
                result = owner.call(label,family,[str(x) for x in args],cwd=ROOT,
                    env=budget.child_environment(slots),phase=phase,timeout=limit,emit=emit,emit_stderr=emit)
            need(size <= MIB,"command log ceiling: " + label)
        except BaseException as exc:
            first_cause(out,label,exc)
            raise
    record = {"argv":[str(x) for x in args],"seconds":time.monotonic()-started,
              "status":result.status,"exit":result.returncode,"tree_empty":result.tree_empty,
              "output_retired":result.output_retired,"cleanup_faults":list(result.cleanup_faults),
              "slots":slots,"started":started,"finished":time.monotonic(),
              "work_end":min(owner.work_end,started+limit),"owner_hard_end":owner.hard_end}
    save(Path(out)/"commands"/(label+".json"),record)
    return record


def worker_args(mode, out, scratch, *, end, **kwargs):
    args = [sys.executable,"-B",str(SELF),mode,"--out",str(out),"--scratch",str(scratch),"--end",str(end)]
    for key,value in kwargs.items():
        args += ["--"+key.replace("_","-"),str(value)]
    return args


def produce():
    import focused_native_setup as setup
    import runner_budget as budget
    import payload
    need(sys.platform == "win32","device proof is an authenticated Windows focused dispatch")
    context = setup.focused_context(SELECTOR)
    need(json.loads(os.environ["FOCUSED_TESTS_JSON"]) == [SELECTOR],"single exact selector")
    out = ROOT/"build/pr-focused/evidence/theta-stageb-shell"
    scratch = Path(os.environ["RUNNER_TEMP"])/("theta-stageb-"+context["run_id"]+"-"+context["run_attempt"])
    need(not out.exists() and not scratch.exists(),"fresh attempt directories; no automatic replay")
    out.mkdir(parents=True);scratch.mkdir()
    began = time.monotonic()
    owner = budget.OwnedBuilds(480,30,180,30)
    setup_end = min(began+180,owner.work_end-30)
    total = budget.hosted_build_slots()
    save(out/"allocation.json",{"capacity":budget.allocation(),"admitted_build_slots":total})
    family = owner.family()
    try:
        owned_command(owner,family,out,"setup-info",worker_args("setup-info",out,scratch,end=setup_end-5),
                      end=setup_end,cap=30,slots=1,phase="source")
        _,_,hook = build_files(scratch)
        runtime = scratch/"runtime"
        owned_command(owner,family,out,"configure",["cmake","--preset","clang-cl-dev","-B",runtime,
            "-DCMAKE_PROJECT_INCLUDE="+str(hook),"-DCMAKE_EXPORT_COMPILE_COMMANDS=ON","-DNW_ENABLE_DLSS=OFF"],
            end=setup_end,cap=30,slots=total,phase="configure")
        owned_command(owner,family,out,"helper-headers",["cmake","--build",runtime,"--target","nw_graph_cli",
            "nw_offline_shaders","nw_offline_display_shader","--parallel",str(total)],
            end=setup_end,cap=120,slots=total)
        helper = runtime/"nw_graph_cli.exe"
        tools = obj(out/"toolchain.json")
        dxc = tools["files"]["dxc.exe"]["path"]
        prepare_start = time.monotonic();prepare_end = min(prepare_start+120,owner.work_end-180)
        remaining(prepare_end,"preparation admission")
        def native(slots,cancel):
            result = owned_command(owner,cancel,out,"common-native",["cmake","--build",runtime,"--target",
                "theta_capture","theta_reader","--parallel",str(slots)],end=min(setup_end,prepare_end),
                cap=120,slots=slots)
            copy_build(out,scratch,min(setup_end,prepare_end))
            return result
        def graphics(slots,cancel):
            script = ("$ErrorActionPreference='Stop'; $c=Get-WindowsCapability -Online | "
                "Where-Object {$_.Name -like 'Tools.Graphics.DirectX*'} | Select-Object -First 1; "
                "if($null -eq $c){throw 'Windows Graphics Tools unavailable'}; "
                "if($c.State -ne 'Installed'){Add-WindowsCapability -Online -Name $c.Name}")
            return owned_command(owner,cancel,out,"graphics-tools",["powershell.exe","-NoProfile","-NonInteractive",
                "-Command",script],end=min(setup_end,prepare_end),cap=120,slots=slots)
        def exporting(name):
            def action(slots,cancel):
                owned_command(owner,cancel,out,name+"-export",worker_args("export",out,scratch,
                    end=min(time.monotonic()+60,prepare_end)-3,name=name,helper=helper,dxc=dxc),
                    end=prepare_end,cap=60,slots=slots)
                donor = {"near":"bad-depth","open":"outward"}.get(name)
                if donor:
                    owned_command(owner,cancel,out,donor+"-compile",worker_args("export",out,scratch,
                        end=min(time.monotonic()+15,prepare_end)-2,name=donor,helper=helper,dxc=dxc),
                        end=prepare_end,cap=15,slots=slots)
            return action
        tasks = [("native","preparation",native),("graphics","preparation",graphics)]
        tasks += [(n,"preparation",exporting(n)) for n in POSITIVES]
        budget.run_independent_owned(tasks,owner=owner,total=total,max_workers=5).require_success()
        owned_command(owner,family,out,"structure",worker_args("structure",out,scratch,
            end=prepare_end-3,helper=helper,reader=runtime/"theta_reader.exe",reader_cap=10),
            end=prepare_end,cap=40,slots=1)
        # Retain exact receipts, not duplicated temporary roundtrip/mutant NWP files.
        for path in (scratch/"structure").glob("*.json"):
            (out/"structure").mkdir(exist_ok=True);shutil.copyfile(path,out/"structure"/path.name)
        prepared = time.monotonic()
        capture_hard = min(prepared+150,owner.work_end-30,owner.hard_end)
        for spec in reference()["protocol"]["packages"]:
            name = spec["name"]
            start = time.monotonic()
            work_end = min(start+reference()["protocol"]["bounds"]["session_work_seconds"][name],
                           capture_hard-30,owner.hard_end-30)
            remaining(work_end,"session admission " + name)
            capture = out/"capture"/name;capture.mkdir(parents=True)
            deadlines = {"start":start,"work_end":work_end,"child_cleanup_end":work_end+20,
                         "parent_normal_end":work_end+22,"forced_retirement_end":work_end+30,
                         "capture_hard_end":capture_hard}
            save(capture/"deadlines.json",deadlines)
            session_owner = budget.OwnedBuilds(work_end+22-start,30,work_end+22-start,8,hard_end=work_end+30)
            original = out/"packages"/(name+".nwp")
            owned_command(session_owner,session_owner.family(),out,name+"-capture",[runtime/"theta_capture.exe",
                name,original,capture,identity(original,4*MIB)["sha256"],repr(work_end),repr(work_end+20)],
                end=work_end+22,cap=work_end+22-time.monotonic(),slots=1,
                native_capture=(name,identity(original,4*MIB)["sha256"]))
            need(obj(capture/"session.json")["first_exit"] == 0,"actual capture success")
        seal_end = min(time.monotonic()+30,owner.work_end)
        owned_command(owner,family,out,"raw-receive",worker_args("raw",out,scratch,end=seal_end-5,
            destination=out/"structure"),end=seal_end,cap=25,slots=1)
        need(sum(len(obj(out/"compiles"/(n+".json"))) for n in NAMES) == 100,"100 package compiler invocations")
        source_binding()
        for path in (scratch/"phases").glob("*.json"):
            (out/"phases").mkdir(exist_ok=True);shutil.copyfile(path,out/"phases"/path.name)
        record = {"status":"PASS","identity":context,"reference":identity(REFERENCE),
            "source_binding":identity(out/"source-binding.json"),"package_count":5,"frame_count":9,
            "readback_calls":26,"raw_bytes":7230988,"elapsed":time.monotonic()-began,
            "started":began,"setup_bound":180,"prepare_elapsed":prepared-prepare_start,
            "capture_started":prepared,"capture_hard_end":capture_hard,
            "owner_work_end":owner.work_end,"owner_hard_end":owner.hard_end,"retirement_confirmed":True,
            "structure":identity(out/"structure/structure.json"),"raw":identity(out/"structure/raw.json"),
            "scopes":reference()["protocol"]["scopes"]}
        save(out/"receipt.json",record)
        artifact_bounds(out)
        save(out/payload.FILE,{"role":ROLE,"identity":context,"files":payload.inventory(out)})
        remaining(seal_end,"producer final seal")
    except BaseException as exc:
        first_cause(out,"producer",exc)
        # Leave the actual original partial attempt in place. Never retry or
        # fabricate a successful payload after a failed command or retirement.
        raise


def manifest(path):
    expected = obj(path)
    required = {"repository","pr_number","head_sha","tree","base_sha","source_ref","selector",
                "run_id","run_attempt","job_id","artifact_id"}
    need(set(expected) == required,"exact dispatch/original manifest fields")
    need(expected["repository"] == "Bateriusz/nodewerk" and str(expected["pr_number"]) == "272" and
         expected["source_ref"] == "refs/heads/work/nw43-grid-shell-source" and expected["selector"] == SELECTOR,
         "foreign original manifest")
    need(all(re.fullmatch(r"[a-f0-9]{40}",expected[k]) for k in ("head_sha","tree","base_sha")),"exact SHA fields")
    need(all(re.fullmatch(r"[1-9][0-9]{0,19}",str(expected[k])) for k in ("run_id","run_attempt","job_id","artifact_id")),
         "actual original IDs required")
    need((expected["head_sha"],expected["tree"]) == (git("rev-parse","HEAD"),git("rev-parse","HEAD^{tree}")),
         "receiver is not at exact reviewed proof head")
    source_binding()
    return expected


def zip_members(original, *, destination=None):
    original = Path(original)
    need(original.stat().st_size <= 64*MIB and not original.is_symlink(),"original ZIP bound")
    seen,total,rows = set(),0,{}
    with zipfile.ZipFile(original) as archive:
        infos = archive.infolist()
        need(len(infos) <= 512,"ZIP entry count")
        for info in infos:
            name = info.filename
            path = PurePosixPath(name)
            need(not path.is_absolute() and "\\" not in name and ":" not in name and
                 all(p not in (".","..","") for p in path.parts) and path.as_posix() == name.rstrip("/"),
                 "unsafe ZIP member name")
            need(name.casefold() not in seen,"duplicate/case-aliased ZIP member")
            seen.add(name.casefold())
            mode = (info.external_attr>>16)&0xffff
            if info.is_dir():
                need(stat.S_IFMT(mode) in (0,stat.S_IFDIR),"non-directory ZIP entry")
                continue
            need(stat.S_IFMT(mode) in (0,stat.S_IFREG) and not info.flag_bits&1,"linked/encrypted ZIP member")
            need(0 <= info.file_size <= 16*MIB,"ZIP member size")
            total += info.file_size
            need(total <= 64*MIB and len(rows) < 384,"ZIP uncompressed/count bound")
            raw = archive.read(info)  # checks the original CRC while reading
            need(len(raw) == info.file_size,"ZIP member length")
            rows[name] = {"bytes":len(raw),"sha256":sha(raw),"crc32":info.CRC,
                          "compressed_bytes":info.compress_size,"external_attributes":info.external_attr}
            if destination is not None:
                target = Path(destination).joinpath(*path.parts)
                need(not target.exists(),"original extraction may not replace a file")
                target.parent.mkdir(parents=True,exist_ok=True)
                target.write_bytes(raw);target.chmod(0o444)
    need(rows,"empty original ZIP")
    return rows


def download_worker(out, expected_file, end):
    """One actual API metadata intake and one original ZIP transfer, no retry."""
    out = Path(out)
    expected = manifest(expected_file)
    need(not (out/"original.zip").exists(),"original ZIP transfer is single-use")
    base = "repos/Bateriusz/nodewerk/actions/"
    fetched = {}
    routes = {
        "run":base+f'runs/{expected["run_id"]}/attempts/{expected["run_attempt"]}',
        "jobs":base+f'runs/{expected["run_id"]}/attempts/{expected["run_attempt"]}/jobs?per_page=100',
        "artifact":base+f'artifacts/{expected["artifact_id"]}',
    }
    for label,route in routes.items():
        result,_ = child(["gh","api",route],end=end,cap=15,cwd=ROOT,out=None,label="api-"+label)
        fetched[label] = json.loads(result.stdout)
        save(out/(label+".json"),fetched[label])
    run, artifact = fetched["run"],fetched["artifact"]
    jobs = fetched["jobs"]["jobs"]
    job, = [j for j in jobs if str(j["id"]) == str(expected["job_id"])]
    need(str(run["id"]) == str(expected["run_id"]) and str(run["run_attempt"]) == str(expected["run_attempt"]) and
         run["head_sha"] == expected["head_sha"] and run["event"] == "workflow_dispatch" and
         run["path"] == ".github/workflows/pr-focused-tests.yml" and run["status"] == "completed" and
         run["head_branch"] == expected["source_ref"].removeprefix("refs/heads/"),"actual original run identity")
    need(job["name"] == "focused-tests" and job["status"] == "completed" and
         any("windows" in str(x).lower() for x in job["labels"]),"actual Windows focused job")
    name = f'focused-tests-272-{expected["head_sha"]}-{expected["run_attempt"]}'
    need(str(artifact["id"]) == str(expected["artifact_id"]) and artifact["name"] == name and not artifact["expired"] and
         str(artifact["workflow_run"]["id"]) == str(expected["run_id"]) and
         artifact["workflow_run"]["head_sha"] == expected["head_sha"] and
         re.fullmatch(r"sha256:[a-f0-9]{64}",artifact["digest"]),"actual artifact ID/name/run/digest")
    need(run["run_started_at"] <= artifact["created_at"] <= run["updated_at"],"artifact attempt time interval")
    # Keep the actual job log on both success and failure; never replace the first attempt.
    for label,route,cap,limit in (
            ("raw-job.log",base+f'jobs/{expected["job_id"]}/logs',15,8*MIB),
            ("original.zip",base+f'artifacts/{expected["artifact_id"]}/zip',60,64*MIB)):
        path = out/label
        import resource
        old_limit = resource.getrlimit(resource.RLIMIT_FSIZE)
        resource.setrlimit(resource.RLIMIT_FSIZE,(limit,old_limit[1]))
        try:
            with path.open("xb") as stream,heartbeat(label):
                result = subprocess.run(["gh","api",route],cwd=ROOT,stdin=subprocess.DEVNULL,stdout=stream,
                    stderr=subprocess.PIPE,timeout=min(cap,remaining(end,label)))
        finally:
            resource.setrlimit(resource.RLIMIT_FSIZE,old_limit)
        need(result.returncode == 0 and not result.stderr,"original transfer: " + label)
        need(path.stat().st_size <= limit,"original transfer size")
        path.chmod(0o444)
    original = identity(out/"original.zip",64*MIB)
    need(original["bytes"] == artifact["size_in_bytes"] and original["sha256"] == artifact["digest"][7:],
         "original API/ZIP length or digest mismatch")
    members = zip_members(out/"original.zip")
    save(out/"original-custody.json",{"expected":expected,"original":original,"members":members,
        "api":{"run":identity(out/"run.json"),"jobs":identity(out/"jobs.json"),"artifact":identity(out/"artifact.json")},
        "job_log":identity(out/"raw-job.log",8*MIB),"run_conclusion":run["conclusion"],"job_conclusion":job["conclusion"]})
    for path in out.iterdir():
        if path.is_file():path.chmod(0o444)
    remaining(end,"original custody seal")
    need(run["conclusion"] == job["conclusion"] == "success","original attempt failed; preserved, no NATIVE approval")


def receive_source(out):
    import focused_native_setup as setup
    import common_reader_transfer
    receipt = obj(Path(out)/"source-binding.json")
    current = source_binding()
    need((receipt["head"],receipt["tree"],receipt["engine"]) == (current["head"],current["tree"],ENGINE),
         "Windows source binding identity")
    need(set(receipt["inputs"]) == set(current["inputs"]),"Windows source pin inventory")
    for name,row in current["inputs"].items():
        old = receipt["inputs"][name]
        need(old["git_blob"] == row["git_blob"] and old["canonical_sha256"] == row["canonical_sha256"],
             "Windows canonical source: " + name)
        raw = read(ROOT/name)
        expected = raw if old["checkout_transform"] == "identity" else raw.replace(b"\n",b"\r\n")
        need(old["checkout_transform"] in ("identity","LF-to-CRLF") and sha(expected) == old["raw_sha256"],
             "Windows raw checkout transform: " + name)
    raw_sources = obj(Path(out)/"source-files.json")
    need(set(raw_sources) == set(setup.tracked_inputs(PATHS)),"full compiled source closure")
    need(obj(Path(out)/"source-objects.json") == common_reader_transfer.source_objects(raw_sources),"all source Git blobs")
    for name,digest in raw_sources.items():
        raw = read(ROOT/name)
        need(digest in (sha(raw),sha(raw.replace(b"\n",b"\r\n"))),"full raw source digest: " + name)
    for name in PATHS:
        raw = read(ROOT/name)
        need(receipt["proof"][name] in ({"bytes":len(raw),"sha256":sha(raw)},
            {"bytes":len(raw.replace(b"\n",b"\r\n")),"sha256":sha(raw.replace(b"\n",b"\r\n"))}),"proof file custody")
    need(read(Path(out)/"build/capture.cpp").replace(b"\r\n",b"\n") == capture_source().encode(),"capture main source")
    build = obj(Path(out)/"build/receipt.json")
    need(build["source"] == receipt and build["generated_source"] == identity(Path(out)/"build/capture.cpp"),"build source tuple")
    for name,row in build["binaries"].items():
        need(row["identity"] == identity(Path(out)/"build"/name),"original executable digest")
    need(set(build["binaries"]) == {"theta_capture.exe","theta_reader.exe"} and len(build["headers"]) == 11 and
         all(value == identity(Path(out)/"build"/name) for name,value in build["headers"].items()),"stock generated headers")
    need(build["toolchain"] == identity(Path(out)/"toolchain.json"),"Windows compiler/linker/DXC receipt")
    for name in POSITIVES:
        need(sha(read(Path(out)/"sources"/(name+".nwgraph"))) == reference()["sources"][name]["sha256"],"original operand source")
    return current


def frozen_linux_tools(workspace, validator, validator_receipt, *, build_allowed, out, end):
    workspace,validator,validator_receipt = Path(workspace),Path(validator),Path(validator_receipt)
    pins = reference()["tool_pins"]
    selected = {}
    for name,row in pins["built_tools"].items():
        binary,receipt = workspace/row["binary"],workspace/row["build_receipt"]
        need(identity(binary) == row["binary_identity"] and identity(receipt) == row["build_receipt_identity"],
             "authenticated existing Linux " + name)
        for source,digest in row["source_sha256"].items():
            need(sha(read(ROOT/source)) == digest,"Linux reuse dependency: " + source)
        selected[name] = str(binary)
    toolroot = workspace/pins["linux_dxc"]["tool_root"]
    for name,value in pins["linux_dxc"]["members"].items():
        need(identity(toolroot/name,64*MIB) == value,"authenticated existing DXC: " + name)
    source = ROOT/"tools/ci/solid_surface_dxil_validator.cc"
    compiler = Path("/usr/bin/g++").resolve()
    need(sha(read(compiler,64*MIB)) == pins["built_tools"]["graph"]["compiler_sha256"],"trusted validator compiler")
    tuple_expected = {"source":identity(source),"compiler":identity(compiler,64*MIB),
                      "dxc_payloads":pins["linux_dxc"]["members"]}
    if not validator.exists() and not validator_receipt.exists():
        need(build_allowed,"one explicit post-CODE validator build is required")
        validator.parent.mkdir(parents=True,exist_ok=True)
        args = [compiler,"-std=c++17","-O2","-Wall","-Wextra","-Werror","-isystem",toolroot/"include",
                source,"-L",toolroot/"lib","-ldxcompiler","-o",validator]
        run,record = child(args,end=end,cap=10,cwd=validator.parent,out=out,label="validator-build")
        need(not run.stdout and not run.stderr,"stock validator build diagnostics")
        version,_ = child([compiler,"--version"],end=end,cap=2,cwd=validator.parent,out=None,label="validator-compiler-version")
        save(validator_receipt,{"status":"PASS","inputs":tuple_expected,"binary":identity(validator),
            "command":record,"compiler_version":version.stdout.decode(),"proof_head":git("rev-parse","HEAD")})
        validator.chmod(0o555);validator_receipt.chmod(0o444)
    frozen = obj(validator_receipt)
    need(frozen["status"] == "PASS" and frozen["inputs"] == tuple_expected and frozen["binary"] == identity(validator),
         "frozen validator complete source/tool/build tuple")
    return {**selected,"toolroot":str(toolroot),"validator":str(validator),"validator_receipt":identity(validator_receipt),
            "tool_pins":sha(json.dumps(pins,sort_keys=True).encode())}


def original_setup(args):
    import focused_native_setup as setup
    out,scratch = Path(args.out),Path(args.scratch)
    expected = manifest(args.manifest)
    custody = obj(out/"original-custody.json")
    need(custody["expected"] == expected and custody["run_conclusion"] == custody["job_conclusion"] == "success",
         "failed or foreign original custody")
    for label,value in custody["api"].items():
        need(identity(out/(label+".json")) == value,"original API metadata changed")
    need(identity(out/"raw-job.log",8*MIB) == custody["job_log"],"original raw job log changed")
    original = out/"original.zip"
    need(identity(original,64*MIB) == custody["original"] and not original.stat().st_mode & 0o222,
         "original immutable ZIP identity")
    artifact = obj(out/"artifact.json")
    run = obj(out/"run.json")
    job, = [j for j in obj(out/"jobs.json")["jobs"] if str(j["id"]) == str(expected["job_id"])]
    need(str(run["id"]) == str(expected["run_id"]) and str(run["run_attempt"]) == str(expected["run_attempt"]) and
         run["head_sha"] == expected["head_sha"] and run["event"] == "workflow_dispatch" and
         run["path"] == ".github/workflows/pr-focused-tests.yml" and run["status"] == "completed" and
         run["head_branch"] == expected["source_ref"].removeprefix("refs/heads/"),"independent original run tuple")
    need(job["name"] == "focused-tests" and job["status"] == "completed" and
         run["conclusion"] == job["conclusion"] == "success" and
         any("windows" in str(x).lower() for x in job["labels"]),"independent successful Windows job")
    need(str(artifact["id"]) == str(expected["artifact_id"]) and artifact["name"] ==
         f'focused-tests-272-{expected["head_sha"]}-{expected["run_attempt"]}' and not artifact["expired"] and
         str(artifact["workflow_run"]["id"]) == str(expected["run_id"]) and
         artifact["workflow_run"]["head_sha"] == expected["head_sha"] and
         run["run_started_at"] <= artifact["created_at"] <= run["updated_at"],"independent original artifact tuple")
    need(artifact["digest"] == "sha256:"+custody["original"]["sha256"] and
         artifact["size_in_bytes"] == custody["original"]["bytes"],"original API digest/length")
    extracted = scratch/"original"
    need(not extracted.exists(),"separate fresh original receiving area")
    extracted.mkdir()
    need(zip_members(original,destination=extracted) == custody["members"],"independent original CRC/member manifest")
    original_out = extracted/"evidence/theta-stageb-shell"
    expected_context = {k:expected[k] for k in ("repository","head_sha","tree","base_sha","source_ref")}
    expected_context.update(source_sha=expected["head_sha"],pr_number=int(expected["pr_number"]),
                            run_id=str(expected["run_id"]),run_attempt=str(expected["run_attempt"]))
    context = setup.receive(original_out,extracted/"focused-receipt.json",ROLE,SELECTOR,expected_context)
    focused = obj(extracted/"focused-receipt.json")
    need(focused["requested"] == focused["collected"] == [SELECTOR],"exact one-selector collection")
    current = receive_source(original_out)
    tools = frozen_linux_tools(args.tools_root,args.validator,args.validator_receipt,
        build_allowed=args.permit_validator_build,out=scratch,end=args.end)
    remaining(args.end,"Linux setup complete")
    save(scratch/"receiver-inputs.json",{"expected":expected,"context":context,"source":current,
        "original_out":str(original_out),"original_zip":str(original),"original_identity":custody["original"],
        "members":custody["members"],"tools":tools,"producer_receipt":identity(original_out/"receipt.json")})


def replay_worker(original_out, scratch, end):
    import nwp_package as wire
    from raster_shader_verify import RasterShaderReplay
    from solid_surface_shader_verify import SolidSurfaceReplay,shared_replay_archive,VERSION
    scratch,original_out = Path(scratch),Path(original_out)
    incoming = obj(scratch/"receiver-inputs.json")
    selected = incoming["tools"]
    structure_record = obj(scratch/"structure/structure.json")
    role_path = scratch/"structure/expected-roles.json"
    need(identity(role_path) == structure_record["expected_roles"],"private independently derived role seal")
    rows = obj(role_path)
    original = {name:read(original_out/"packages"/(name+".nwp"),4*MIB) for name in NAMES}
    models = {name:wire.decode_package(raw,allow_dev=False) for name,raw in original.items()}
    work = scratch/"dxil";work.mkdir()
    class FrozenReplay(SolidSurfaceReplay):
        def _setup(self):
            if self.tool_ready:return
            self.started = time.monotonic()
            self.root,self.work = Path(selected["toolroot"]),work
            self.dxc,self.validator = self.root/"bin/dxc",Path(selected["validator"])
            need(self._run([self.dxc,"--version"]) == VERSION,"authenticated DXC version")
            self.tool_ready = True
        def _run(self, argv):
            prior = self.expires
            self.expires = min(prior,time.monotonic()+15)
            try:
                print("START theta replay tool " + Path(argv[0]).name,flush=True)
                return super()._run(argv)
            except BaseException as exc:
                first_cause(scratch,"DXIL tool "+Path(argv[0]).name,exc)
                raise
            finally:
                self.expires = prior
    checked, by_slot, key_ids = [],{},{}
    pairs = {"linux":0,"windows":0}
    with shared_replay_archive(scratch/"unused-authenticated-archive-cache",owned_group=True):
        with FrozenReplay(expires=end) as tooling:
            replay = RasterShaderReplay(tooling)
            signature = replay.signature
            def counted(raw,path,platform,layout,role):
                result = signature(raw,path,platform,layout,role)
                pairs[platform] += 1
                return result
            replay.signature = counted
            for row in rows:
                remaining(end,"actual shader descriptor")
                name = row["package"]
                need(row["package_sha256"] == sha(original[name]),"actual original role package")
                selected_slot, = [s for s in models[name].shaders if s.shader_id == row["shader_id"]]
                need(sha(selected_slot.blob) == row["actual_dxil_sha256"] and
                     sha(row["hlsl"].encode()) == row["hlsl_sha256"],"actual role/HLSL bytes")
                key = (row["hlsl_sha256"],row["entry_point"],row["target"],tuple(row["thread_group"]),row["family"])
                key_id = key_ids.setdefault(key,len(key_ids))
                result = replay.verify(hlsl=row["hlsl"],slot=key_id,actual_dxil=selected_slot.blob,
                    entry_point=row["entry_point"],target=row["target"],thread_group=tuple(row["thread_group"]),family=row["family"])
                report = {k:v for k,v in row.items() if k != "hlsl"}
                report.update(result,semantic_key=key_id)
                if name in ("bad-depth","outward"):
                    donor = reference()["protocol"]["donors"][name]
                    parent = by_slot[donor["parent"],row["shader_id"]]
                    differs = result["canonical_ir_sha256"] != parent["canonical_ir_sha256"]
                    need(differs == (row["shader_id"] in donor["shader_ids"]),
                         "ordinary source rejects exactly the declared donor programs")
                    report["ordinary_parent_program_rejected"] = differs
                by_slot[name,row["shader_id"]] = report
                checked.append(report)
                save(scratch/"dxil-partial.json",{"completed_actual_slots":len(checked),"rows":checked,
                    "metrics":tooling.metrics(),"validator_dump_pairs":pairs})
                print(f"PROGRESS theta DXIL slots={len(checked)}/173 keys={tooling.compile_count}/45",flush=True)
            metrics = tooling.metrics()
            need(metrics["distinct_compiles"] == 45 and metrics["matched_slots"] == 173 and
                 pairs == {"linux":45,"windows":173},"actual 45/173 replay counts")
    need(all(identity(original_out/"packages"/(name+".nwp"),4*MIB)["sha256"] == sha(raw)
             for name,raw in original.items()),"original changed during DXIL replay")
    remaining(end,"DXIL final receipt")
    save(scratch/"dxil.json",{"status":"PASS","rows":checked,"metrics":metrics,"validator_dump_pairs":pairs,
        "claim":"canonical compiler-pair equality; no cross-host DXIL byte identity"})


def timing_intake(out):
    out = Path(out)
    receipt = obj(out/"receipt.json")
    need(receipt["status"] == "PASS" and 0 < receipt["elapsed"] < 480 and receipt["retirement_confirmed"],
         "producer aggregate/retirement result")
    need(receipt["package_count"] == 5 and receipt["frame_count"] == 9 and
         receipt["readback_calls"] == 26 and receipt["raw_bytes"] == 7230988,"producer exact matrix")
    need(0 < receipt["prepare_elapsed"] <= 120,"preparation phase")
    for label in ("setup-info","configure","helper-headers","common-native","graphics-tools"):
        command = obj(out/"commands"/(label+".json"))
        need(command["status"] == "succeeded" and command["tree_empty"] and command["output_retired"] and
             command["finished"] < receipt["started"]+180,"setup command retirement: " + label)
    ch = min(receipt["capture_started"]+150,receipt["owner_work_end"]-30,receipt["owner_hard_end"])
    need(receipt["capture_hard_end"] == ch,"hard capture clipping")
    previous_end = receipt["capture_started"]
    for name in NAMES:
        timing = obj(out/"capture"/name/"deadlines.json")
        command = obj(out/"commands"/(name+"-capture.json"))
        work = min(timing["start"]+reference()["protocol"]["bounds"]["session_work_seconds"][name],
                   ch-30,receipt["owner_hard_end"]-30)
        need(timing["start"] >= previous_end and timing["work_end"] == work > timing["start"] and
             timing["child_cleanup_end"] == work+20 and timing["parent_normal_end"] == work+22 and
             timing["forced_retirement_end"] == work+30 <= ch and timing["capture_hard_end"] == ch,
             "distinct serial capture/cleanup windows")
        need(command["finished"] < work+22 and command["status"] == "succeeded" and
             command["tree_empty"] and command["output_retired"] and not command["cleanup_faults"],
             "actual session retirement")
        previous_end = command["finished"]
    return receipt


def receive(args):
    from linux_owned import Command,LinuxOwner
    import runner_budget as budget
    import portable_cpu
    need(sys.platform == "linux","Linux original receiver")
    scratch = Path(args.scratch).resolve()
    need(not scratch.exists(),"independent receiving directory must be fresh")
    scratch.mkdir(parents=True)
    began = time.monotonic()
    owner = LinuxOwner(180,20)
    try:
        try:
            capacity = budget.allocation()
            cpu = capacity["workers"]
        except portable_cpu.UnsupportedCPU as exc:
            need(args.private_one_slot and os.environ.get("GITHUB_ACTIONS") != "true", "observable CPU allocation required")
            cpu,capacity = 1,{"workers":1,"fallback":"private typed conservative one-slot","type":type(exc).__name__,"cause":str(exc)}
        available = budget.linux_available_memory()
        workers = min(2,budget.production_verifier_workers(cpu,available,2))
        save(scratch/"allocation.json",{"capacity":capacity,"available_memory_bytes":available,"workers":workers})
        def command(mode,cap,reserve):
            cutoff = min(time.monotonic()+cap,owner.work_end-10)
            observer = cutoff-reserve
            remaining(observer,mode+" admission")
            argv = worker_args(mode,args.out,scratch,end=observer,manifest=args.manifest,
                tools_root=args.tools_root,validator=args.validator,validator_receipt=args.validator_receipt)
            if args.permit_validator_build:argv.append("--permit-validator-build")
            return Command("theta/"+mode,argv,ROOT,os.environ.copy(),cap,deadline=cutoff)
        owner.run([command("linux-setup",20,5)],workers=1)
        owner.run([command("linux-structure",40,5)],workers=1)
        if workers == 2:
            owner.run([command("linux-dxil",90,10),command("linux-raw",20,5)],workers=2)
        else:
            # Only actual measured resource admission justifies this serial lane.
            owner.run([command("linux-dxil",90,10)],workers=1)
            owner.run([command("linux-raw",20,5)],workers=1)
        remaining(owner.work_end,"final receipt reserve")
        inputs = obj(scratch/"receiver-inputs.json")
        original_out = Path(inputs["original_out"])
        need(identity(inputs["original_zip"],64*MIB) == inputs["original_identity"],"original ZIP final rehash")
        for name,value in inputs["members"].items():
            need(identity(scratch/"original"/name) == {k:value[k] for k in ("bytes","sha256")},"original member final rehash")
        source_binding()
        need(obj(scratch/"dxil.json")["status"] == obj(scratch/"structure/raw.json")["status"] ==
             obj(scratch/"structure/structure.json")["status"] == "PASS","all independent receiving arms")
        save(scratch/"NATIVE-reception.json",{"status":"PASS","identity":inputs["expected"],
            "original_zip":inputs["original_identity"],"elapsed":time.monotonic()-began,
            "owner_work_seconds":180,"cleanup_seconds":20,"workers":workers,"all_groups_retired":True,
            "source":identity(scratch/"receiver-inputs.json"),"structure":identity(scratch/"structure/structure.json"),
            "raw":identity(scratch/"structure/raw.json"),"dxil":identity(scratch/"dxil.json"),
            "timing":timing_intake(original_out),"scope":reference()["protocol"]["scopes"]})
        remaining(owner.work_end,"sealed final receipt")
    except BaseException as exc:
        first_cause(scratch,"Linux receiving",exc)
        raise


def download(args):
    from linux_owned import Command,LinuxOwner
    need(sys.platform == "linux","bounded original transfer owner")
    out = Path(args.out).resolve()
    need(not out.exists(),"original transfer directory already exists; no retry")
    out.mkdir(parents=True)
    owner = LinuxOwner(90,10)
    argv = worker_args("download-worker",out,out,end=owner.work_end-5,manifest=args.manifest)
    try:
        owner.run([Command("theta/original-transfer",argv,ROOT,os.environ.copy(),90,deadline=owner.work_end)],workers=1)
    except BaseException as exc:
        first_cause(out,"original transfer",exc)
        for path in out.iterdir():
            if path.is_file():path.chmod(0o444)
        raise


def preflight(args):
    """CPU/source-only review intake; no DXC, build, export, original replay or device."""
    import nw03_compiler as compiler
    start = time.monotonic()
    binding = source_binding(published=False)
    r = reference()
    raw = reference_raw(r)
    workspace = Path(args.tools_root)
    hp = r["tool_pins"]["built_tools"]["graph"]
    helper = workspace/hp["binary"]
    need(identity(helper) == hp["binary_identity"],"preflight existing helper")
    for name,value in hp["source_sha256"].items():need(sha(read(ROOT/name)) == value,"preflight helper source")
    counts,keys,donors = {},set(),{}
    with compiler._verified_nw02_executable(helper,helper.parent,expected_hash=hp["binary_identity"]["sha256"]):
        for name in POSITIVES:
            _,_,leaf,roles = generated_sources(name)
            counts[name] = {"roles":len(roles),"frame_instructions":len(leaf.frame_body)+1,
                           "resources":len(leaf.resources),"roots":len(leaf.roots)}
            for role in roles:
                g = role.generated
                keys.add((g.hlsl_sha256,g.entry_point,g.target,tuple(g.thread_group),g.family))
            for donor,d in r["protocol"]["donors"].items():
                if d["parent"] != name:continue
                changed = [donor_hlsl(donor,role.generated.hlsl) for role in roles if role.shader_id in d["shader_ids"]]
                need(len({sha(h.encode()) for h in changed}) == 1,"one literal donor source")
                donors[donor] = {"shader_ids":d["shader_ids"],"hlsl_sha256":sha(changed[0].encode())}
    need(len(keys) == 43,"source-only positive semantic keys")
    need(sum(r["mesh"]["scale33"][i][:3] != r["mesh"]["scale33"][first][:3]
             for i,first in enumerate(r["mesh"]["first"])) == 75,"physical alias/First discrimination")
    out = Path(args.out);out.mkdir(parents=True,exist_ok=True)
    (out/"capture.cpp").write_text(capture_source(),encoding="utf-8",newline="\n")
    save(out/"preflight.json",{"status":"PASS","source":binding,"sources":counts,"positive_keys":43,"all_keys":45,
        "donors":donors,"literal_reference_files":{k:{"bytes":len(v),"sha256":sha(v)} for k,v in raw.items()},
        "capture_cpp":identity(out/"capture.cpp"),"seconds":time.monotonic()-start,
        "native_export_build_or_device":False})


def main():
    modes = ("preflight","setup-info","export","structure","raw","download","download-worker",
             "receive","linux-setup","linux-structure","linux-dxil","linux-raw")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode",choices=modes)
    for name in ("out","scratch","manifest","tools-root","validator","validator-receipt","helper","reader","dxc","destination","name"):
        parser.add_argument("--"+name)
    parser.add_argument("--end",type=float)
    parser.add_argument("--reader-cap",type=float,default=5)
    parser.add_argument("--permit-validator-build",action="store_true")
    parser.add_argument("--private-one-slot",action="store_true")
    args = parser.parse_args()
    need(args.out is not None,"explicit evidence directory")
    if args.mode == "preflight":return preflight(args)
    if args.mode == "download":return download(args)
    if args.mode == "receive":return receive(args)
    need(args.scratch is not None and args.end is not None,"owned worker cutoff/scratch")
    start,cpu = time.monotonic(),os.times()
    scratch = Path(args.scratch);scratch.mkdir(parents=True,exist_ok=True)
    status = "FAIL"
    try:
        remaining(args.end,args.mode)
        if sys.platform == "win32":
            import focused_native_setup
            focused_native_setup.focused_context(SELECTOR)
        if args.mode == "setup-info":windows_setup_info(args.out,args.end)
        elif args.mode == "export":export_worker(args.out,scratch,args.name,args.helper,args.dxc,args.end)
        elif args.mode == "structure":structure(args.out,scratch/"structure",args.helper,args.reader,args.end,args.reader_cap)
        elif args.mode == "raw":raw_receive(args.out,args.destination,args.end)
        elif args.mode == "download-worker":download_worker(args.out,args.manifest,args.end)
        elif args.mode == "linux-setup":original_setup(args)
        else:
            inputs = obj(scratch/"receiver-inputs.json")
            original_out = Path(inputs["original_out"])
            if args.mode == "linux-structure":
                structure(original_out,scratch/"structure",inputs["tools"]["graph"],inputs["tools"]["reader"],args.end,5)
                timing_intake(original_out)
            elif args.mode == "linux-dxil":replay_worker(original_out,scratch,args.end)
            elif args.mode == "linux-raw":raw_receive(original_out,scratch/"structure",args.end)
        remaining(args.end,args.mode+" completion")
        status = "PASS"
    except BaseException as exc:
        first_cause(args.out if sys.platform == "win32" else scratch,args.mode,exc)
        raise
    finally:
        after = os.times()
        save(scratch/"phases"/(args.mode+("-"+args.name if args.name else "")+".json"),{
            "status":status,"mode":args.mode,"started":start,"finished":time.monotonic(),
            "observer_end":args.end,"wall_seconds":time.monotonic()-start,
            "process_cpu_seconds":after.user+after.system-cpu.user-cpu.system,
            "children_cpu_seconds":after.children_user+after.children_system-cpu.children_user-cpu.children_system})


if __name__ == "__main__":
    main()
