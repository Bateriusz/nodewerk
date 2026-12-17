"""Disposable, CPU-only M3 Work shader compilation witness. Never a required test."""
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci"), str(ROOT / "tests"), str(ROOT)]
SELECTOR = "tests/pr_focused/work_chain15_dxc.py::test_two_neutral_work_arms_with_pinned_dxc"
ROLE = "nw42-packed15-work-compile.v1"
ENTRY = "RetainedImageWorkCS"
TARGET = "cs_6_0"
FLAGS = ("-T", TARGET, "-E", ENTRY, "-HV", "2021", "-O2", "-Qstrip_reflect", "-Qstrip_debug")
TOOLS = ("dxc.exe", "dxcompiler.dll", "dxil.dll")
ARM = {"small": (4, 3, 4), "max": (1024, 17, 12)}
DONOR = ROOT / "fixtures/graphs/channels15/neutral-static-lit.nwgraph"
SOURCE_PATHS = (SELECTOR.split("::")[0], DONOR.relative_to(ROOT).as_posix(),
                "tests/test_nw06_work_chain15.py", "tests/test_nw06_ramp15.py",
                "tools/nw03_compiler.py", "tools/nw06_work_chain15.py", "tools/nw06_ramp15.py",
                "tools/nw06_static_retained.py", "tools/nw06_retained.py",
                "tools/nw06_multipart_images.py", "tools/offline_shader_pack.py")
HLSL_LIMIT, DXIL_LIMIT, ARCHIVE_LIMIT = 256 << 10, 8 << 20, 64 << 20
LOG_TAIL = 2048
HEX = re.compile(r"[a-f0-9]{64}")


def need(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def member(path, limit):
    need(path.is_file() and not path.is_symlink() and
         0 < path.stat().st_size <= limit, f"invalid size or path for {path.name}")
    return path


def file_hash(path, limit):
    with member(path, limit).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def json_bytes(doc):
    return (json.dumps(doc, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def store_json(path, value):
    scratch = path.with_suffix(".pending")
    with scratch.open("xb") as stream:
        stream.write(json_bytes(value))
    os.replace(scratch, path)


def load_json(path, limit):
    with member(path, limit).open("rb") as stream:
        answer = json.load(stream)
    need(type(answer) is dict, f"expected object in {path.name}")
    return answer


def check_arm_shader(role, limit=HLSL_LIMIT):
    from nw06_retained_layout import V3_IMAGE_ROOT, V3_INIT

    shader = role.generated
    actual = (role.shader_id, role.root_signature_id, shader.entry_point, shader.target,
              shader.family, tuple(shader.thread_group))
    need(actual == (100, V3_IMAGE_ROOT, ENTRY, TARGET, V3_INIT, (64, 1, 1)),
         "not the stock RDL3 INIT Work role")
    raw = shader.hlsl.encode("utf-8")
    need(0 < len(raw) <= limit and b"\r" not in raw and shader.hlsl_sha256 == digest(raw),
         "generated Work HLSL exceeds its extent or disagrees with role identity")
    return shader, raw


def arm_graph(arm):
    from test_nw06_work_chain15 import graph, max_rows

    need(arm in ARM, "unknown Work arm")
    return graph() if arm == "small" else graph(tuple(max_rows()), width=1024, height=1024,
                                                origin_q15=-8192, step_x_q15=48, step_y_q15=24)


def prepare_work(arm):
    import nw03_compiler as compiler
    import nw06_retained as retained
    from nw06_work_chain15 import Chain
    from nw06_retained_layout import V3_TABLE_TYPE

    graph = arm_graph(arm)
    document, diagnostics = compiler.parse_graph_text(graph)
    need(document is not None and not diagnostics, "neutral Work source admission failed")
    scene = retained.read(document)
    size, fcount, dispatches = ARM[arm]
    need(scene.version == 3 and (scene.width, scene.height) == (96, 96) and
         isinstance(scene.image, Chain) and len(scene.image.filters) == fcount and
         (scene.image.ramp.width, scene.image.ramp.height) == (size, size),
         "fixture does not match the reviewed neutral topology and extent")
    leaf = retained.lower_program(document)
    roles = tuple(role for role in leaf.shaders if role.generated.entry_point.startswith("RetainedImage"))
    names = (ENTRY, "RetainedImageStore15CS") + ("RetainedImageMip15CS",) * (dispatches - 2)
    need(tuple(x.generated.entry_point for x in roles) == names and
         any(x.type == V3_TABLE_TYPE for x in leaf.parameters),
         "ordinary RDL3 lowering did not retain the exact image stage sequence")
    init = [tuple(x.value for x in step.operands) for step in leaf.initialization
            if step.opcode == "init.dispatch" and step.operands[-1].value == roles[0].shader_id]
    need(init == [((size*size + 63)//64, 1, 1, 100)], "work did not bind the exact RDL3 INIT dispatch")
    shader, raw = check_arm_shader(roles[0])
    return shader, raw, {"arm": arm, "graph_sha256": digest(graph.encode()),
                         "donor_sha256": file_hash(DONOR, HLSL_LIMIT), "hlsl_sha256": shader.hlsl_sha256,
                         "hlsl_bytes": len(raw), "extent": size, "stages": dispatches,
                         "shader_id": roles[0].shader_id, "root_signature_id": roles[0].root_signature_id,
                         "group": list(shader.thread_group), "specialization_key": shader.specialization_key,
                         "entry": ENTRY, "target": TARGET}


def archive_custody(path, pin, hashes):
    need(type(pin) is str and HEX.fullmatch(pin) and file_hash(path, ARCHIVE_LIMIT) == pin,
         "stock bootstrap DXC archive does not match the reviewed pin")
    wanted = {f"bin/x64/{n}": n for n in TOOLS}
    seen = set()
    with ZipFile(path) as archive:
        need(len(archive.infolist()) <= 1024, "DXC archive has too many members")
        for info in archive.infolist():
            label = wanted.get(info.filename.replace("\\", "/").casefold())
            if label is None:
                continue
            need(label not in seen and not stat.S_ISLNK(info.external_attr >> 16) and
                 0 < info.file_size <= ARCHIVE_LIMIT and not info.is_dir(), "ambiguous DXC archive member")
            with archive.open(info) as raw:
                need(hashlib.file_digest(raw, "sha256").hexdigest() == hashes.get(label),
                     f"active {label} differs from pinned archive")
            seen.add(label)
    need(seen == set(TOOLS), "missing x64 DXC/DLL distribution members")


def guard_windows():
    need(sys.platform == "win32" and os.environ.get("GITHUB_ACTIONS") == "true" and
         os.environ.get("GITHUB_JOB") == "focused-tests" and
         os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch",
         "exact authenticated Windows Focused route required")


def clip_deadline(start_ms, wall_now, clock_now):
    need(type(start_ms) is str and bool(re.fullmatch(r"[0-9]{13}", start_ms)), "missing authenticated Focused start")
    elapsed = wall_now - int(start_ms) / 1000
    # Root job is 20m. Keep 3m upload plus 30s for evidence verification/finalization.
    need(0 <= elapsed < 990, "Focused job budget not available")
    return clock_now + 990 - elapsed


def sanitize(value, roots):
    for path in roots:
        text = str(path)
        if text:
            value = re.sub(re.escape(text), "<private>", value, flags=re.IGNORECASE)
            value = re.sub(re.escape(text.replace("\\","/")), "<private>", value, flags=re.IGNORECASE)
    return "".join(c if c.isprintable() or c in "\n\t" else "?" for c in value)[-LOG_TAIL:]


def guard_process(argv, cwd, folder, executable, call_count):
    expected = ([str(executable), "--version"] if call_count == 0 else
                [str(executable), *FLAGS, "-Fo", "work.dxil", "work.hlsl"])
    need(call_count in (0,1) and argv == expected and
         (cwd is None if call_count == 0 else Path(cwd).resolve() == folder),
         "ordinary compile emitted an unexpected command")
    return expected[1:]


def tool_hashes(executable):
    return {name: file_hash(executable.with_name(name), ARCHIVE_LIMIT) for name in TOOLS}


def worker(arm):
    guard_windows()
    import nw03_compiler as compiler

    folder = Path.cwd().resolve()
    request = load_json(folder / "request.json", 16384)
    need(set(request) == {"arm", "source", "executable", "tool_hashes"} and request["arm"] == arm and
         request["source"] == os.environ.get("GITHUB_SHA"), "foreign compile arm request")
    executable = Path(request["executable"])
    need(executable.is_absolute() and executable.name.casefold() == "dxc.exe" and not executable.is_symlink() and
         tool_hashes(executable) == request["tool_hashes"], "worker did not receive the verified DXC distribution")
    start = time.monotonic()
    stage = {"phase": "ordinary-retained-source"}
    stage_path = folder / "first-command.json"
    store_json(stage_path, stage)
    raw_run = subprocess.run
    calls = []

    def observe(argv, *args, **kwargs):
        # Observe the real compiler invocation without replacing its source, flags or return value.
        index = len(calls)
        command = guard_process(argv, kwargs.get("cwd"), folder, executable, index)
        phase = "dxc-version" if index == 0 else "dxc-compile"
        record = {"phase": phase, "argv": ["dxc.exe", *command], "input": facts}
        store_json(stage_path, record)
        calls.append(record)
        result = raw_run(argv, *args, **kwargs)
        roots = (folder, ROOT, executable.parent, os.environ.get("USERPROFILE", ""))
        record.update(code=result.returncode, stdout=sanitize(result.stdout or "", roots),
                      stderr=sanitize(result.stderr or "", roots))
        store_json(stage_path, record)
        if phase == "dxc-compile" and result.returncode == 0:
            try:
                member(folder / "work.dxil", DXIL_LIMIT)
            except ValueError as exc:
                record.update(phase="dxc-output-limit", detail=str(exc))
                store_json(stage_path, record)
                raise
        return result

    shader, raw, facts = prepare_work(arm)
    stage["identity"] = facts
    store_json(stage_path, stage)
    with patch.object(compiler.subprocess, "run", observe):
        output = compiler.compile_generated_shader(shader, folder / "work.dxil",
                    dxc_executable=str(executable), optimization="O2",
                    allow_unpinned_dxc=False, allow_test_payloads=False)
    need(len(calls) == 2 and calls[1]["code"] == 0 and
         tuple(output["dxc_flags"]) == FLAGS and not output["is_test_container"] and
         output["validation"].get("shader_model") == TARGET and
         output["hlsl_sha256"] == digest(raw), "missing signed exact Work compile")
    staged = member(folder / "work.hlsl", HLSL_LIMIT * 2).read_bytes()
    need(staged == shader.hlsl.replace("\n", os.linesep).encode(), "staged Work changed before DXC")
    blob = output["blob"]
    need(0 < len(blob) <= DXIL_LIMIT and file_hash(folder / "work.dxil", DXIL_LIMIT) == digest(blob),
         "compiled blob exceeds bounds or does not bind to accepted container")
    store_json(folder / "work-result.json", {**facts, "source": request["source"],
               "staged_hlsl_sha256": digest(staged), "staged_hlsl_bytes": len(staged),
               "dxil_sha256": digest(blob), "dxil_bytes": len(blob), "flags": list(FLAGS),
               "validation": "stock signed SM6.0 container accepted",
               "version_probe": calls[0], "command": calls[1],
               "worker_elapsed_seconds": round(time.monotonic()-start,3)})


def verify_result(folder, arm, source):
    receipt = load_json(folder / "work-result.json", 16384)
    size, _, stages = ARM[arm]
    need(receipt.get("arm") == arm and receipt.get("source") == source and
         (receipt.get("extent"), receipt.get("stages")) == (size, stages) and
         receipt.get("graph_sha256") == digest(arm_graph(arm).encode()) and
         receipt.get("donor_sha256") == file_hash(DONOR, HLSL_LIMIT),
         "arm receipt differs from reviewed graph and source")
    hlsl = member(folder / "work.hlsl", 2*HLSL_LIMIT).read_bytes()
    need(digest(hlsl) == receipt.get("staged_hlsl_sha256") and len(hlsl) == receipt.get("staged_hlsl_bytes") and
         digest(hlsl.replace(b"\r\n",b"\n")) == receipt.get("hlsl_sha256") and
         0 < len(hlsl.replace(b"\r\n",b"\n")) == receipt.get("hlsl_bytes") <= HLSL_LIMIT,
         "unstaged or changed HLSL evidence")
    dxil = member(folder / "work.dxil", DXIL_LIMIT)
    need(receipt.get("dxil_sha256") == file_hash(dxil,DXIL_LIMIT) and receipt.get("dxil_bytes") == dxil.stat().st_size
         and receipt.get("flags") == list(FLAGS) and receipt.get("entry") == ENTRY and receipt.get("target") == TARGET
         and receipt.get("validation") == "stock signed SM6.0 container accepted" and
         receipt.get("command",{}).get("code") == 0, "missing or changed validated DXIL evidence")
    return receipt


def test_two_neutral_work_arms_with_pinned_dxc():
    from types import SimpleNamespace
    import development
    import bunt_raster_native as stock_native
    from debris_retained_geometry import Deadline, save_failure, seal
    import runner_budget as budget

    guard_windows()
    identity = development.context()
    selected = development.selectors(os.environ["FOCUSED_TESTS_JSON"])
    need(identity.get("role") == "focused-tests" and identity["source_sha"] == identity["head_sha"] and
         selected == [SELECTOR] and development.focused_workload(ROOT,identity,selected,"windows") == "native-serial",
         "the isolated M3 compile must be the singleton selector on the stock authenticated route")
    source = identity["source_sha"]
    members = {}
    for entry in development.git(ROOT,"ls-tree",source,"--",*SOURCE_PATHS).splitlines():
        metadata, name = entry.split("\t",1)
        mode, kind, oid = metadata.split()
        need(mode == "100644" and kind == "blob" and name not in members and
             bool(re.fullmatch(r"[a-f0-9]{40}",oid)), "untracked/nonregular Focused source input")
        members[name] = oid
    need(set(members) == set(SOURCE_PATHS), "selector or emitter input not tracked at the authenticated head")
    temp = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    evidence = ROOT / "build/pr-focused/evidence"
    target = evidence / "work-chain15-dxc"
    for parent in (evidence, evidence.parent, evidence.parent.parent):
        need(not parent.is_symlink() and not parent.is_junction() and parent.resolve() == parent,
             "linked Focused evidence root")
    target.mkdir(parents=True, exist_ok=False)
    record = {"role": ROLE, "identity": identity, "selector": SELECTOR, "status": "FAILED",
              "source_blobs": members, "stages": {},
              "coverage": "offline Work compile only; no rendering, runtime, NWP/PE or hardware"}
    roots = (ROOT,temp,os.environ.get("USERPROFILE",""))
    def needs_time(stage):
        need(time.monotonic() < owner.work_end, f"M3 work deadline: {stage}")

    def probe(name, args, *, cwd, timeout):
        result = owner.call("toolchain/" + name, owner.family(), args, cwd=cwd,
                            env=budget.child_environment(1), phase="source", timeout=timeout,
                            emit=lambda _: None, emit_stderr=lambda _: None)
        return SimpleNamespace(returncode=result.returncode, stdout=result.tail.decode(errors="replace"),
                               stderr=result.stderr_tail.decode(errors="replace"))

    current_phase = "job-budget"
    try:
        outer_end = clip_deadline(os.environ.get("NW_CI_FOCUSED_STARTED_MS"),time.time(),time.monotonic())
        owner = budget.OwnedBuilds(210,20,90,15,hard_end=outer_end)
        current_phase = "stock-bootstrap"
        # The stock verifier authenticates banner, active PATH location and
        # exact bootstrapped candidate. Independently hash its archive members.
        executable = Path(shutil.which("dxc.exe") or "").resolve(strict=True)
        need(executable.is_file() and executable.name.casefold() == "dxc.exe", "stock Windows DXC unavailable")
        bootstrap = temp / "nw01-bootstrap-provenance.json"
        member(bootstrap, 65536)
        pins = load_json(ROOT / "tools/nw01/toolchain-sources.json", 65536)
        first = stock_native.toolchain(ROOT,bootstrap,executable,source,probe=probe)
        known = {name:first["files"][name]["sha256"] for name in TOOLS}
        bootstrap_source = json.loads(bootstrap.read_text(encoding="utf-8-sig"))["tools"]["DXC"]["source"]
        current_phase = "stock-archive"
        stock_cache = temp / "nw01-download-cache"
        need(Path(os.environ["NW01_DOWNLOAD_CACHE"]).resolve(strict=True) == stock_cache and
             not stock_cache.is_symlink() and not stock_cache.is_junction(), "unexpected stock archive cache")
        archive = stock_cache / "DXC.zip"
        need(archive.is_file(), "stock pinned DXC archive unavailable; an exact preinstalled banner is insufficient")
        archive_custody(archive,pins["dxc"]["sha256"],known)
        needs_time(current_phase)
        record["toolchain"] = {"bootstrap_sha256":first["bootstrap_sha256"],
                               "archive_sha256":pins["dxc"]["sha256"],"dxc_banner":first["dxc_banner"],
                               "tool_hashes":known,"identity_rules_sha256":first["identity_rules_sha256"],
                               "bootstrap_source":bootstrap_source}

        current_phase = "compile-arms"
        with tempfile.TemporaryDirectory(prefix="work15-", dir=temp) as private:
            base = Path(private)
            total = budget.hosted_build_slots()
            record["allocation"] = {"total_slots": total, "workers": min(total,2)}

            def arm_task(arm):
                def run(slots,family):
                    folder = base / arm
                    folder.mkdir()
                    store_json(folder/"request.json", {"arm":arm,"source":source,
                              "executable":str(executable),"tool_hashes":known})
                    attempt = {"allocated_slots":slots,"python_phase":"offline-compile-worker"}
                    record["stages"][arm] = attempt
                    began = time.monotonic()
                    result = None
                    try:
                        result = owner.call(arm + "/worker",family,
                                 [sys.executable,"-I","-B",str(Path(__file__).resolve()),"--work15-worker",arm],
                                 cwd=folder,env=budget.child_environment(slots),phase="build",
                                 emit=lambda _: None,emit_stderr=lambda _: None)
                        proof = verify_result(folder,arm,source)
                        version = proof["version_probe"]
                        need((version["stdout"] + "\n" + version["stderr"]).strip() == first["dxc_banner"],
                             "compiled arm banner differs from the authenticated DXC/validator")
                        need(time.monotonic() <= began + 90, "arm proof exceeded its cold-work deadline")
                        needs_time(arm+"/proof")
                        attempt["result"] = proof
                    except BaseException as exc:
                        result = getattr(exc,"result",result)
                        attempt["failure"] = sanitize(str(exc),roots)
                        if (folder/"first-command.json").is_file():
                            try:
                                attempt["first_command"] = load_json(folder/"first-command.json",16384)
                            except (OSError,ValueError) as evidence_error:
                                attempt["secondary_evidence_error"] = sanitize(str(evidence_error),roots)
                        raise
                    finally:
                        if result is not None:
                            fault = None if result.primary is None else asdict(result.primary)
                            if fault:
                                fault["detail"] = sanitize(fault["detail"],roots)
                            attempt["retirement"] = {"code":result.returncode,"status":result.status,
                                "tree_empty":result.tree_empty,"output_retired":result.output_retired,
                                "primary":fault,"cleanup_faults":[sanitize(x,roots) for x in result.cleanup_faults],
                                "stdout":sanitize(result.tail.decode(errors="replace"),roots),
                                "stderr":sanitize(result.stderr_tail.decode(errors="replace"),roots)}
                        attempt["elapsed_seconds"] = round(time.monotonic()-began,3)
                return run

            outcome = budget.run_independent_owned(
                [(arm,arm,arm_task(arm)) for arm in ARM],owner=owner,max_workers=2,total=total)
            record["outcomes"] = {item.name:item.status for item in outcome.arms}
            if any(item.fault for item in outcome.arms):
                record["first_arm_failure"] = min(
                    (asdict(item.fault) for item in outcome.arms if item.fault),
                    key=lambda v: v["observed_at"])
                record["first_arm_failure"]["detail"] = sanitize(record["first_arm_failure"]["detail"],roots)
            outcome.require_success()
        current_phase = "post-toolchain"
        after = stock_native.toolchain(ROOT,bootstrap,executable,source,probe=probe)
        need(after == first, "tool identity changed across the proof")
        need(development.context() == identity, "checkout identity changed across the proof")
        needs_time("retired proof")
        current_phase = "seal-retired-evidence"
        record["status"] = "PASSED"
        seal(target / "observation.json", record, Deadline(owner.work_end,"M3 retired proof"))
    except BaseException as exc:
        record["status"] = "FAILED"
        record["failure"] = {"phase":current_phase,"first":sanitize(str(exc),roots)}
        if "first_arm_failure" in record:
            record["failure"]["first"] = record["first_arm_failure"]
            record["failure"]["retirement_or_parent_detail"] = sanitize(str(exc),roots)
        result = getattr(exc,"result",None)
        if result is not None and "first_arm_failure" not in record:
            record["failure"]["command"] = None if result.primary is None else result.primary.command
            record["failure"]["code"] = result.returncode
            record["failure"]["stdout"] = sanitize(result.tail.decode(errors="replace"),roots)
            record["failure"]["stderr"] = sanitize(result.stderr_tail.decode(errors="replace"),roots)
            record["failure"]["cleanup_faults"] = [sanitize(x,roots) for x in result.cleanup_faults]
        try:
            save_failure(target / "observation.json", record)
        except (OSError,ValueError) as evidence_error:
            print("M3 evidence write secondary: "+sanitize(str(evidence_error),roots),flush=True)
        raise


def test_portable_work_source_and_boundary():
    from dataclasses import replace
    import pytest
    import nw06_retained as retained
    import nw03_compiler as compiler
    import development

    assert development.selectors(json.dumps([SELECTOR])) == [SELECTOR]
    assert development.focused_workload(ROOT,{"base_sha":development.git(ROOT,"rev-parse","HEAD")},
                                       [SELECTOR],"windows") == "native-serial"
    if sys.platform != "win32":
        with pytest.raises(ValueError,match="authenticated Windows"):
            guard_windows()
    for arm, expected_bytes in (("small",20433),("max",99073)):
        shader, raw, facts = prepare_work(arm)
        assert len(raw) == facts["hlsl_bytes"] == expected_bytes
        assert shader.entry_point == ENTRY and shader.hlsl_sha256 == digest(raw)
    with pytest.raises(ValueError,match="unknown"):
        arm_graph("foreign")
    scene, diagnostics = compiler.parse_graph_text(arm_graph("small"))
    assert not diagnostics
    role, = (r for r in retained.lower_program(scene).shaders if r.generated.entry_point == ENTRY)
    with pytest.raises(ValueError,match="stock RDL3"):
        check_arm_shader(replace(role,root_signature_id=99))
    with pytest.raises(ValueError,match="HLSL exceeds"):
        check_arm_shader(role,limit=1)


def test_portable_exact_archive_binding_and_deadline(tmp_path):
    import pytest

    good = tmp_path / "synthetic.zip"
    payloads = {name:("NOT A TOOL/"+name).encode() for name in TOOLS}
    with ZipFile(good,"w") as archive:
        for name, raw in payloads.items():
            archive.writestr("bin/x64/"+name,raw)
    pin = file_hash(good,ARCHIVE_LIMIT)
    hashes = {k:digest(v) for k,v in payloads.items()}
    archive_custody(good,pin,hashes)
    with pytest.raises(ValueError,match="archive does not match"):
        archive_custody(good,"00"*32,hashes)
    with pytest.raises(ValueError,match="differs from pinned archive"):
        archive_custody(good,pin,hashes | {"dxil.dll":"00"*32})
    with ZipFile(good,"a") as archive:
        archive.writestr("BIN/X64/DXC.EXE",b"NOT A TOOL")
    with pytest.raises(ValueError,match="ambiguous"):
        archive_custody(good,file_hash(good,ARCHIVE_LIMIT),hashes)
    with pytest.raises(ValueError,match="missing authenticated"):
        clip_deadline("",1770000000,200)
    with pytest.raises(ValueError,match="budget not available"):
        clip_deadline("1770000000000",1770000991,200)
    assert clip_deadline("1770000000000",1770000060,200) == 1130
    exe = tmp_path / "dxc.exe"
    assert guard_process([str(exe),"--version"],None,tmp_path,exe,0) == ["--version"]
    with pytest.raises(ValueError,match="unexpected command"):
        guard_process([str(exe),*FLAGS,"-Fo","work.dxil","foreign.hlsl"],tmp_path,tmp_path,exe,1)
    assert sanitize(str(tmp_path)+"\\work.hlsl",(tmp_path,)) == "<private>\\work.hlsl"


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "--work15-worker" or sys.argv[2] not in ARM:
        raise SystemExit("closed internal Work compile worker; launch through the authenticated selector")
    worker(sys.argv[2])
