"""Separate non-qualifying timing witness. Never enters the R2.1 held build path."""
from concurrent.futures import ThreadPoolExecutor
import ctypes as C
from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import tempfile
import threading
import time
import uuid
import zipfile

# Shared source/clock/retirement plumbing only. Never invoke owner.run,
# owner.run_owned, or patch its selector or unconditional active-DLL HOLD.
from owner import (BASE, BRANCH, CARRY, FILES as HELD_FIXTURE_FILES, HOME, REPO, SOURCE, TWO_ARM,
                   WORKFLOW, WORKFLOW_SHA, Meter, admission, child_env, fixed_outputs, need, normal,
                   output_evidence, private_bytes, private_json, python_chain, read, sealed_facts)

NODE="tests/focused_windows_nw295_neutral_timing_only.py::test_two_package_bound_leaves_timing_only"
ROLE="nw295-neutral-windows-timing-only"
FILES=HELD_FIXTURE_FILES|{NODE.split("::")[0],HOME+"timing_owner.py"}


def stock_timing_identity():
    need(sys.platform=="win32" and os.environ.get("GITHUB_ACTIONS")=="true"
         and os.environ.get("GITHUB_EVENT_NAME")=="workflow_dispatch"
         and os.environ.get("GITHUB_SERVER_URL")=="https://github.com"
         and os.environ.get("GITHUB_REPOSITORY")==REPO
         and os.environ.get("GITHUB_REF")=="refs/heads/"+BRANCH
         and not os.environ.get("NODEWERK_NW03_TEST_DIGEST"),"stock hosted timing-only identity required")
    identity=json.loads(os.environ["NW_CI_CONTEXT"])
    run=os.environ.get("GITHUB_RUN_ID","")
    head=os.environ.get("GITHUB_SHA","")
    attempt=os.environ.get("GITHUB_RUN_ATTEMPT")
    need(re.fullmatch(r"[1-9]\d{0,19}",run) and re.fullmatch(r"[0-9a-f]{40}",head)
         and attempt=="1"
         and identity==dict(role="focused-tests",repository=REPO,source_sha=head,source_ref="refs/heads/"+BRANCH,
                     pr_number=299,head_sha=head,base_sha=BASE,run_id=run,run_attempt=attempt)
         and json.loads(os.environ["FOCUSED_TESTS_JSON"])==[NODE]
         and re.fullmatch(r"\d{13}",os.environ.get("NW_CI_FOCUSED_STARTED_MS",""))
         and os.environ.get("GITHUB_WORKFLOW_REF")==REPO+"/"+WORKFLOW+"@refs/heads/"+BRANCH
         and os.environ.get("GITHUB_WORKFLOW_SHA")==head,"foreign stock workflow/source/timing selector")
    return identity


def run(root,fixture):
    # In-job source/identity only; one-use approval, exact provider run ID and
    # original stock named same-attempt uploader/ZIP join are external.
    identity=stock_timing_identity()
    state={}
    try:
        return run_timing(root,fixture,identity,state)
    except BaseException as exc:
        fault=state.get("first_fault",{"stage":state.get("stage","metadata"),"kind":type(exc).__name__})
        failure=dict(schema=ROLE+"-failure-v1",role=ROLE,status="failure",qualifies=False,
                     identity=identity,selected=NODE,first_fault=fault,metadata=state.get("metadata"),
                     retired_commands=state.get("records",[]))
        try:
            private_json(output_evidence(root)/"nw295-neutral-timing-only.failure.json",failure)
        except BaseException as secondary:
            print("Timing-only failure witness could not be sealed: "+type(secondary).__name__,flush=True)
        raise


def sdk_pins(sdk_version):
    """The exact read-only stock film SDK roots, not a provisioning/CLI trial."""
    from ci.film_toolchain import SDK, sdk_file
    sdk=normal(Path(os.environ["WindowsSdkDir"]).resolve(strict=True),True)
    vc=normal(Path(os.environ["VCToolsInstallDir"]).resolve(strict=True),True)
    selected={name:normal(sdk_file(os.environ,sdk,sdk_version,name,*args)) for name,args in SDK.items()}
    for key,name,package in (("INCLUDE","yvals_core.h",vc/"include"),
                             ("INCLUDE","vcruntime.h",vc/"include"),
                             ("LIB","libcmt.lib",vc/"lib/x64"),
                             ("LIB","libcpmt.lib",vc/"lib/x64")):
        first=next((Path(piece.strip().strip('"'))/name for piece in os.environ[key].split(";")
                    if piece.strip() and (Path(piece.strip().strip('"'))/name).is_file()),None)
        need(first is not None and first.resolve()==(package/name).resolve(strict=True),
             "selected SDK/MSVC file changed")
        selected[name]=normal(first.resolve(strict=True))
    return selected


def official_dxc_zip(root,rt,provenance,paths):
    """Use only the original bounded archive already admitted by stock setup."""
    contract=json.loads(read(root/"tools/nw01/toolchain-sources.json",64*1024))["dxc"]
    pinned="1.8.2407"
    sha="e2627f004f0f9424d8c71ea1314d04f38c5a5096884ae9217f1f18bd320267b5"
    uri="https://github.com/microsoft/DirectXShaderCompiler/releases/download/v1.8.2407/dxc_2024_07_31.zip"
    tool=provenance["tools"]["DXC"]
    need(contract["sha256"]==sha and contract["url_template"].format(version=pinned)==uri
         and tool["expected_version"]==pinned
         and tool["source"] in ("cached-pinned-artifact","downloaded-pinned-artifact")
         and normal(Path(tool["executable"]).resolve(strict=True))==paths["dxc"],
         "HOLD: stock DXC bootstrap did not select the admitted official archive/source/version")
    stated=Path(os.environ["NW01_DOWNLOAD_CACHE"])
    cache=rt/"nw01-download-cache"
    archive=cache/"DXC.zip"
    need(stated==cache and archive.is_file(),"HOLD: original stock DXC ZIP is unavailable in the pinned cache")
    payload=read(archive,128*1024**2)
    need(sha256(payload).hexdigest()==sha,"HOLD: original stock DXC ZIP digest differs")
    member_facts={}
    with zipfile.ZipFile(io.BytesIO(payload)) as original:
        rows=original.infolist()
        need(0<len(rows)<=512,"unbounded stock DXC archive directory")
        for role,base in (("dxc","dxc.exe"),("dxcompiler.dll","dxcompiler.dll"),("dxil.dll","dxil.dll")):
            name="bin/x64/"+base
            candidates=[m for m in rows if m.filename.replace("\\","/").casefold()==name]
            need(len(candidates)==1 and candidates[0].filename==name,"missing/aliased exact stock DXC member")
            member,=candidates
            mode=member.external_attr>>16
            need(not member.is_dir() and not stat.S_ISLNK(mode) and not member.flag_bits&1
                 and 0<member.file_size<=64*1024**2 and 0<member.compress_size<=len(payload),
                 "unbounded or nonregular stock DXC archive member")
            with original.open(member,"r") as stream:
                raw=stream.read(member.file_size+1)
            need(len(raw)==member.file_size and raw==read(paths[role],64*1024**2),
                 "HOLD: installed DXC tool or sibling differs from its original archive member")
            member_facts[name]=dict(bytes=len(raw),sha256=sha256(raw).hexdigest())
    return dict(source=tool["source"],version=pinned,url=uri,
                stock_archive_sha256=sha,stock_archive_bytes=len(payload),members=member_facts)


def windows_rule_argv(command):
    """Audited stock argv subset: quoted spaces, literal slashes, no shell edits."""
    need(0<len(command)<=32767 and not re.search(r'[\x00-\x08\x0a-\x1f&|<>%^!]',command),
         "foreign shell syntax in generated tool command")
    words=[]
    i=0
    while i<len(command):
        if command[i] in " \t":
            i+=1
            continue
        if command[i:i+2]=='""' and (i+2==len(command) or command[i+2] in " \t"):
            words.append("")
            i+=2
            continue
        token=[]
        quoted=False
        while i<len(command) and (quoted or command[i] not in " \t"):
            c=command[i]
            if c=='"':
                # Adjacent quotes and backslash-escaped quotes are not emitted in
                # any selected executable/options position. Do not reinterpret them.
                need((i==0 or command[i-1] not in '\\"')
                     and (i+1==len(command) or command[i+1]!='"'),
                     "unsupported quote escapes in generated tool command")
                quoted=not quoted
            else:
                token.append(c)
            i+=1
        need(not quoted and bool(token),"unclosed or empty generated tool argument")
        words.append("".join(token))
    need(bool(words),"empty generated tool command")
    return words


def rule_executable_path(word,name):
    # Literal drive-rooted EXE syntax, not a Ninja substitution, UNC/device
    # name, stream, relative path or collection of drive paths.
    win=word.replace("\\","/")
    need(re.fullmatch(r"[A-Za-z]:/(?:[^/\\:*?\"<>|$]+/)*[^/\\:*?\"<>|$]+",win)
         and all(p not in (".","..") and p==p.rstrip(" .") for p in win[3:].split("/"))
         and win.rsplit("/",1)[-1].casefold()==name,
         "missing, unexpanded or non-absolute "+name+" operand in generated tool rule")
    return Path(word).resolve(strict=True)


def checked_rule_executable(word,name):
    return normal(rule_executable_path(word,name))


def stock_shell():
    """Only stock Windows cmd.exe may be a regular, non-reparse hardlink."""
    root=Path(os.environ["SystemRoot"])
    path=root/"System32/cmd.exe"
    shell=rule_executable_path(os.environ["COMSPEC"],"cmd.exe")
    need(root.is_absolute() and path==path.resolve(strict=True) and shell==path,
         "foreign configured stock COMSPEC")
    for item in (path,*path.parents):
        st=item.lstat()
        need(not (getattr(st,"st_file_attributes",0)&0x400)
             and (stat.S_ISREG(st.st_mode) if item==path else stat.S_ISDIR(st.st_mode)),
             "foreign stock COMSPEC file or ancestor")
    key=lambda st:(st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_nlink)
    start=path.stat()
    need(0<start.st_size<=2*1024**2,"stock COMSPEC outside bounded read")
    with path.open("rb") as stream:
        raw=stream.read(2*1024**2+1)
        opened=os.fstat(stream.fileno())
    need(key(start)==key(opened)==key(path.stat()) and len(raw)==start.st_size
         and raw.startswith(b"MZ"),"stock COMSPEC changed or is not PE")
    return path,dict(path=path.as_posix(),identity=key(start),sha256=sha256(raw).hexdigest())


COMPILE_PREFIX="${LAUNCHER}${CODE_CHECK}"


def no_wrappers_operand(word):
    # This is the one exact CMake stock prefix. No arbitrary expansion,
    # repeated/reordered expression or delimiter is admitted.
    need(word.startswith(COMPILE_PREFIX) and len(word)>len(COMPILE_PREFIX)
         and word[len(COMPILE_PREFIX)] not in " \t",
         "missing exact stock compile/RC prefix at executable position")
    return word[len(COMPILE_PREFIX):]


def ninja_lines(raw):
    text=raw.decode("utf-8-sig").replace("\r\n","\n")
    need(not re.search(r"[\x00-\x08\x0b-\x1f]",text),"foreign Ninja control bytes")
    # Retain even literal-dollar pairs, fold only Ninja's odd-dollar newline.
    return re.sub(r"(?<!\$)((?:\$\$)*)\$\n[ \t]*",r"\1",text).split("\n")


def ninja_edge(line):
    # Find the literal grammar delimiter, not the "$:" in a drive pathname.
    # Only the actual selected rule word is consumed, never edge dependencies.
    i=6
    while i<len(line):
        if line[i]=="$":
            i+=1
            need(i<len(line),"truncated Ninja edge escape")
        elif line[i]==":":
            match=re.fullmatch(r"[ \t]*([A-Za-z0-9_.-]+)(?:[ \t]+.*)?",line[i+1:])
            need(match is not None,"unexpanded or missing concrete Ninja edge rule")
            return line[6:i].strip(),match[1]
        i+=1
    raise RuntimeError("Ninja edge missing literal rule separator")


def ninja_selection(rules,graph):
    """Closed stock single-config graph; reject even unrelated wrapper bindings."""
    definitions={}
    declared=set()
    used={}
    includes=[]
    for label,lines in (("rules",ninja_lines(rules)),("graph",ninja_lines(graph))):
        scope=None
        seen_bindings=set()
        for line in lines:
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            binding=re.fullmatch(r"[ \t]*([A-Za-z0-9_.-]+)[ \t]*=[ \t]*(.*)",line)
            if binding:
                key,value=binding.groups()
                local=line.startswith((" ","\t"))
                need(not local or scope is not None,"unknown scoped Ninja binding")
                if not local:
                    scope=None
                # CMake omits empty generated variables. Explicit empty values
                # also qualify, but no nonempty or repeated cell is admitted in
                # either actual global file, any rule, or any concrete edge.
                if key in ("LAUNCHER","CODE_CHECK"):
                    cell=(scope,key)
                    need(not value.strip() and cell not in seen_bindings,
                         "nonempty or ambiguous Ninja LAUNCHER/CODE_CHECK binding")
                    seen_bindings.add(cell)
                if key=="command":
                    need(local and scope is not None and scope[0]=="rule",
                         "lowercase Ninja command binding outside declared rule")
                    name=scope[1]
                    need(name not in definitions,"ambiguous generated Ninja command")
                    definitions[name]=value
                continue
            need(not line.startswith((" ","\t")),"foreign indented Ninja syntax")
            scope=None
            directive=re.fullmatch(r"(include|subninja)[ \t]+(.+)",line)
            if directive:
                # The sole include shares the parent scope (neither scoped
                # subninja nor unparsed include file can change the proof).
                need(label=="graph" and directive[1]=="include"
                     and directive[2] in ("CMakeFiles/rules.ninja",r"CMakeFiles\rules.ninja"),
                     "unexpected generated Ninja include/subninja context")
                includes.append(line)
            elif line.startswith("rule "):
                name=line[5:].strip()
                need(label=="rules" and re.fullmatch(r"[A-Za-z0-9_.-]+",name)
                     and name not in declared,"duplicate or foreign generated Ninja rule")
                scope=("rule",name)
                declared.add(name)
            elif line.startswith("build "):
                need(label=="graph" and len(includes)==1,"generated edge before the exact rules include")
                outputs,name=ninja_edge(line)
                need(name=="phony" or name in declared,"unknown concrete Ninja rule")
                used.setdefault(name,[]).append(outputs)
                scope=("edge",outputs)
            elif line.startswith("pool "):
                scope=("pool",line[5:])
            else:
                need(line.startswith("default "),"unknown generated Ninja statement")
        # A global assignment can appear in the included file, too; all
        # nonempty protected bindings were refused in each shared-scope file.
    need(len(includes)==1,"missing or duplicate stock Ninja rules include")
    return definitions,declared,used


def tool_in_ninja_rule(raw,role,tools,stock_cmd,empty_bindings_verified):
    # Read the single literal Ninja command assignment; stock build-argument
    # substitutions are not expanded. They cannot select an executable.
    command=raw.strip().replace("$:",":").replace("$ "," ")
    if role=="link":
        # CMake 3.30.2 emits exactly this cmd /C envelope around the
        # PRE_LINK / link / POST_BUILD sequence, not a general shell script.
        wrapper=re.fullmatch(r'("[^"]+"|[^" \t]+)[ \t]+/C[ \t]+"\$PRE_LINK[ \t]+&&[ \t]+(.*?)[ \t]+&&[ \t]+\$POST_BUILD"',command)
        if wrapper:
            shell,=windows_rule_argv(wrapper[1])
            need(rule_executable_path(shell,"cmd.exe")==stock_cmd,
                 "foreign generated Ninja command shell")
            command=wrapper[2]
        args=windows_rule_argv(command)
        need(len(args)>=11 and args[1:3]==["-E","vs_link_exe"]
             and checked_rule_executable(args[0],"cmake.exe")==tools["cmake"]
             and args[3]=="--intdir=$OBJECT_DIR"
             and args[4].startswith("--rc=") and args[5].startswith("--mt=")
             and args[6:9]==["--manifests","$MANIFESTS","--"]
             and args.count("--")==1,
             "missing or ambiguous stock generated Ninja CMake link wrapper")
        word=args[9]
    else:
        need(empty_bindings_verified and role in ("cl","rc"),
             "unknown or unaudited generated compiler slot")
        args=windows_rule_argv(command)
        if role=="rc" and args[0].replace("\\","/").rsplit("/",1)[-1].casefold()=="cmcldeps.exe":
            # CMake emits shim RC src dep out prefix cl binpath followed by RC
            # arguments. The preprocessor at argv[6] is not the RC at argv[7].
            need(len(args)>=9 and args[1:5]==["RC","$in","$DEP_FILE","$out"]
                 and checked_rule_executable(args[0],"cmcldeps.exe")==
                 normal((tools["cmake"].parent/"cmcldeps.exe").resolve(strict=True))
                 and checked_rule_executable(args[6],"cl.exe")==tools["cl"],
                 "foreign generated Ninja RC dependency wrapper")
            word=no_wrappers_operand(args[7])
        else:
            word=no_wrappers_operand(args[0])
    return checked_rule_executable(word,role+".exe")


@lru_cache(maxsize=1)
def fixture_metadata_selector():
    # Literal sibling from the already source-checked fixture; no ambient
    # module selection and no worker startup under this unique import name.
    path=normal(Path(__file__).with_name("assets.py"))
    spec=spec_from_file_location("nw295_private_timing_artifact_metadata",path)
    need(spec is not None and spec.loader is not None,"missing sealed fixture metadata selector")
    module=module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.configured_artifact_pe


def configured_inputs(directory,source,tools,configuration,kind):
    """Observe actual CMake inputs and generated tool rules for selected targets."""
    configured_artifact_pe=fixture_metadata_selector()
    raw=read(directory/"CMakeCache.txt",2*1024**2)
    rows=raw.decode("utf-8-sig").splitlines()
    values={}
    for line in rows:
        if line.startswith(("#","//")) or "=" not in line:
            continue
        key,value=line.split("=",1)
        name=key.split(":",1)[0]
        need(name not in values,"ambiguous actual CMake cache key")
        values[name]=value
    need(Path(values["CMAKE_HOME_DIRECTORY"]).resolve()==source
         and values["CMAKE_GENERATOR"]=="Ninja" and values["CMAKE_BUILD_TYPE"]==configuration,
         "foreign CMake project or build profile")
    pin={"CMAKE_CXX_COMPILER":"cl","CMAKE_LINKER":"link","CMAKE_MAKE_PROGRAM":"ninja"}
    if kind=="root":
        pin.update(CMAKE_RC_COMPILER="rc",NW_DXC_EXECUTABLE="dxc")
        pair=("nw295_neutral_film_ordinary", "nw295_neutral_film_rgt1")
        compiled=(*pair,"nw_graph_cli")
        resources=pair
    elif kind=="probe":
        pin.update(Python3_EXECUTABLE="python",NW11_DXC_EXECUTABLE="dxc")
        compiled=("nw11_capability_probe",)
        resources=()
    elif kind=="studio":
        pin.update(Python3_EXECUTABLE="python")
        compiled=("nodewerk-studio-preview",)
        resources=()
    else:
        raise RuntimeError("foreign timing configure role")
    for key,role in pin.items():
        # The pinned toolchain can set these normal variables with NO_CACHE.
        # The actual selected compiler and linker rules below remain mandatory.
        if key in ("CMAKE_CXX_COMPILER","CMAKE_LINKER") and key not in values:
            continue
        path=normal(Path(values[key]).resolve(strict=True))
        need(path==tools[role],"configured CMake executable is not the selected tool: "+role)
    reply=normal(directory/".cmake/api/v1/reply",True)
    index,=sorted(reply.glob("index-*.json"))
    registry=json.loads(read(index,2*1024**2))
    member=registry["reply"]["toolchains-v1"]["jsonFile"]
    need(type(member) is str and re.fullmatch(r"toolchains-v1-[a-zA-Z0-9_-]+\.json",member),
         "foreign configured compiler metadata path")
    tc_bytes=read(reply/member,2*1024**2)
    selected,=[d for d in json.loads(tc_bytes)["toolchains"] if d["language"]=="CXX"]
    need(selected["compiler"]["id"]=="MSVC" and
         normal(Path(selected["compiler"]["path"]).resolve(strict=True))==tools["cl"],
         "generated CMake compiler identity differs")
    if kind in ("studio","probe") and "_Python3_EXECUTABLE" in values:
        need(normal(Path(values["_Python3_EXECUTABLE"]).resolve(strict=True))==tools["python"],
             "FindPython generated interpreter selection differs")
    hook=r"(?:CMAKE_)?(?:RULE_LAUNCH_(?:COMPILE|LINK)|(?:C|CXX|RC)_(?:COMPILER_LAUNCHER|LINKER_LAUNCHER|CLANG_TIDY|CPPCHECK|CPPLINT|INCLUDE_WHAT_YOU_USE))"
    need(not any(re.fullmatch(hook,key) and value.strip() for key,value in values.items()),
         "configured CMake cache contains a compilation launcher or checker")
    # Use the already-requested stock File API, not an extra CMake query.
    def model_bytes(member,pattern):
        need(type(member) is str and re.fullmatch(pattern,member),"foreign CMake model path")
        return read(reply/member,2*1024**2)
    model_raw=model_bytes(registry["reply"]["codemodel-v2"]["jsonFile"],r"codemodel-v2-[a-zA-Z0-9_-]+\.json")
    config,=json.loads(model_raw)["configurations"]
    need(config["name"]==configuration,"foreign configured target-model profile")
    models={}
    outputs={}
    for target in compiled:
        entry,=[row for row in config["targets"] if row["name"]==target]
        target_raw=model_bytes(entry["jsonFile"],r"target-[a-zA-Z0-9_-]+\.json")
        actual=json.loads(target_raw)
        need(actual["name"]==target and actual["id"]==entry["id"] and actual["type"]=="EXECUTABLE"
             and any(group["language"]=="CXX" for group in actual["compileGroups"]),
             "missing exact configured executable/compile target")
        relative=("nw295-bin/" if target in resources else "")+target+".exe"
        outputs[target]=(directory/configured_artifact_pe(actual["artifacts"],relative)).resolve()
        need(outputs[target].is_relative_to(directory) and outputs[target].suffix.casefold()==".exe",
             "foreign configured executable edge output")
        models[target]=sha256(target_raw).hexdigest()

    rules_bytes=read(directory/"CMakeFiles/rules.ninja",8*1024**2)
    graph_bytes=read(directory/"build.ninja",8*1024**2)
    definitions,declared,used=ninja_selection(rules_bytes,graph_bytes)
    shell,shell_facts=stock_shell()
    selected_edges={}
    expected=[(stem,role,targets) for stem,role,targets in (
        ("CXX_COMPILER","cl",compiled),("CXX_EXECUTABLE_LINKER","link",compiled),
        ("RC_COMPILER","rc",resources)) if targets]
    for stem,role,targets in expected:
        for target in targets:
            prefix=stem+"__"+target+"_"
            suffixes=(configuration,) if role=="link" else (
                "unscanned_"+configuration,"scanned_"+configuration)
            group=[name for suffix in suffixes if (name:=prefix+suffix) in declared]
            concrete=[(name,edge) for name in group for edge in used.get(name,())]
            need(bool(concrete) and len({edge for _,edge in concrete})==len(concrete),
                 "missing or ambiguous concrete generated edge for "+target+"/"+role)
            for name in group:
                need(name in definitions and tool_in_ninja_rule(definitions[name],role,tools,shell,True)==tools[role],
                     "effective generated Ninja rule does not bind selected "+target+"/"+role)
            for name,edge in concrete:
                primary=edge.split(" | ",1)[0].replace("$:",":").replace("$ "," ").replace("\\","/")
                need(bool(primary) and "$" not in primary,
                     "unexpanded primary generated Ninja edge output")
                if role=="link":
                    need(len(concrete)==1 and (directory/primary).resolve()==outputs[target],
                         "link edge does not produce the configured executable")
                else:
                    # Stock CMake support dirs for these same-root targets.
                    stem_path=("CMakeFiles/"+target+".dir/").casefold()
                    need(primary.casefold().startswith(stem_path)
                         and primary.casefold().endswith(".res" if role=="rc" else ".obj"),
                         "compile/RC edge does not belong to selected target")
            selected_edges[target+"/"+role]=dict(
                declared=group,actual=[dict(rule=name,output=edge) for name,edge in concrete])
    return dict(cache_sha256=sha256(raw).hexdigest(),rules_sha256=sha256(rules_bytes).hexdigest(),
                build_graph_sha256=sha256(graph_bytes).hexdigest(),target_models=models,
                codemodel_sha256=sha256(model_raw).hexdigest(),selected_edges=selected_edges,
                shell=shell_facts,toolchains_sha256=sha256(tc_bytes).hexdigest(),
                tools=sealed_facts({role:tools[role] for role in pin.values()}))


def run_timing(root, fixture, identity, state):
    sys.path[:0] = [str(root/"tools"), str(root/"tools/ci")]
    from ci import bounded_build as bb, runner_budget
    rt=normal(Path(os.environ["RUNNER_TEMP"]).resolve(strict=True),True)
    work=normal(Path(tempfile.mkdtemp(prefix="nw295-neutral-",dir=rt)),True)
    diagnostics=work/"owned-diagnostics"
    diagnostics.mkdir()
    state["diagnostic_root"]=diagnostics
    m, started, u, clock = admission(root,fixture,bb,identity,state)
    import nw03_compiler as compiler
    native_now=time.monotonic()
    admitted_upper=u+(native_now-m)
    hard_end=m+930-(u-started)
    need(native_now>=m and 0<=admitted_upper-started<=185
         and hard_end-20-native_now>=725 and abs(time.time()-admitted_upper)<=5,
         "actual native admission loses original 185/725 margin")
    clock["native_admission_utc_upper"]=admitted_upper
    clock["native_admission_since_metadata_retire"]=native_now-m
    owner = runner_budget.OwnedBuilds(hard_end-20-native_now,75,150,20,hard_end=hard_end)
    # Own one non-resetting time envelope. Each phase gets a smaller cutoff;
    # normal Job retirement/EOF must still occur before that phase's deadline.
    family = owner.family()
    phase_times={"source":{"start":0.0}}
    def elapsed():
        return round(time.monotonic()-m,6)
    def finish_phase(name,end):
        actual=time.monotonic()
        need(actual<=end,"timing-only "+name+" slice expired")
        phase_times[name]["end"]=round(actual-m,6)
    meter = Meter()
    meter.snapshot()
    temp = work/"tmp"
    temp.mkdir()
    temp_dirs = []
    for label in ("root", "peer"):
        private_tmp = temp/label
        private_tmp.mkdir()
        temp_dirs.append(private_tmp)
    envs = tuple(child_env(d) for d in temp_dirs)
    read_lock = threading.Lock()
    records = state["records"] = []
    first_fault_lock = threading.Lock()
    dxc_runtime = None
    def first_fault(stage,kind):
        with first_fault_lock:
            state.setdefault("first_fault",{"stage":stage,"kind":kind})
    slot_lock = (threading.Lock(), threading.Lock())

    class FixedJob(bb._WindowsJob):
        def __init__(self, mask, helpers, cpu):
            self.cpu=cpu
            self.accounting_ready=False
            super().__init__(helpers)
            try:
                info = bb._ExtendedLimit()
                info.basic.flags = 0x2000 | 0x10  # kill-on-close and exact affinity
                info.basic.affinity = mask
                self._checked(self.api.SetInformationJobObject(self.handle, 9, C.byref(info), C.sizeof(info)))
                back = bb._ExtendedLimit()
                self._checked(self.api.QueryInformationJobObject(self.handle, 9, C.byref(back), C.sizeof(back), None))
                need(back.basic.flags & 0x2000 and back.basic.flags & 0x10
                     and not back.basic.flags & (0x0800 | 0x1000)
                     and back.basic.affinity == mask and mask.bit_count() == 2,
                     "exact Job affinity or nonbreakaway read-back failed")
                self.accounting_ready=True
            except BaseException:
                super().close()
                raise

        def close(self):
            # Stock construction can invoke this virtual method before its
            # own SetInformationJobObject succeeds. Do not query or replace
            # that original failure during the unadmitted close.
            if not self.accounting_ready:
                return super().close()
            try:
                account=bb._Accounting()
                self._checked(self.api.QueryInformationJobObject(self.handle,1,C.byref(account),
                                                                  C.sizeof(account),None))
                self.cpu.update(user_100ns=int(account.times[0]),kernel_100ns=int(account.times[1]),
                                total_processes=int(account.total),active_at_capture=int(account.active))
            finally:
                super().close()

    def start_phase(name,cap,reserve):
        now=time.monotonic()
        need(now+cap+reserve<=owner.work_end,"insufficient absolute downstream margin")
        phase_times[name]={"start":round(now-m,6)}
        return now+cap

    def call(lane, name, args, work_end, cwd=root):
        # The ports never back-pressure a tool or print compiler paths. On a
        # truly excessive stream the native bounded owner observes a fault.
        output = [bytearray(), bytearray()]
        def drain(which):
            def write(raw):
                need(len(output[which]) + len(raw) <= 1024 * 1024, "owned stream outside bound")
                output[which].extend(raw)
            return write
        with slot_lock[lane]:
            began = time.monotonic()
            need(began < work_end <= owner.work_end, "expired native stage")
            env = dict(envs[lane])
            helpers = bb._hosted_msvc_helpers(env)
            if helpers:
                env["_MSPDBSRV_ENDPOINT_"] = "nwci-" + uuid.uuid4().hex
            window = bb.Window(work_end, work_end+20, owner.hard_end, 20)
            cpu={}
            receipt = bb._run(name, [str(a) for a in args], cwd, env, family, window,
                              drain(0), emit_stderr=drain(1),
                              job_factory=lambda: FixedJob(meter.masks[lane], helpers, cpu),
                              child_factory=lambda *a: bb._WindowsChild(*a, separate_stderr=True))
            ended = time.monotonic()
            primary=receipt.primary
            complete=(receipt.output_retired and receipt.safe_to_release and receipt.returncode is not None
                      and (receipt.status=="succeeded" or primary is not None and primary.phase=="exit"))
            measured_cpu=(set(cpu)=={"user_100ns","kernel_100ns","total_processes","active_at_capture"}
                          and cpu["user_100ns"]>=0 and cpu["kernel_100ns"]>=0
                          and cpu["total_processes"]>=2 and cpu["active_at_capture"]==0)
            valid=(receipt.status=="succeeded" and complete and ended<=work_end and measured_cpu
                   and family.first_fault is None)
            if not valid:
                # Wake/close sibling admission first. This stock fault latch
                # is lock-only; no buffers, sinks, formatting or filesystem.
                family.fail(name,"timing-owner-contract","invalid same-owner timing/CPU/retirement")
                causal=family.first_fault
                first_fault(causal.command,causal.phase)
            streams=tuple(map(bytes,output)) if complete else (receipt.tail,receipt.stderr_tail)
            with read_lock:
                records.append(dict(name=name,lane=lane,start=round(began-m,6),end=round(ended-m,6),
                    exit=receipt.returncode,retired=receipt.safe_to_release,eof=receipt.output_retired,state=receipt.status,
                    cpu=cpu if valid else None,stream_scope="complete-original" if complete else "partial-stock-tails",
                    stdout_sha256=sha256(streams[0]).hexdigest(),stderr_sha256=sha256(streams[1]).hexdigest()))
            if not valid:
                try:
                    for tag,raw in zip(("stdout","stderr"),streams,strict=True):
                        private_bytes(diagnostics/(name+"."+tag+("" if complete else ".partial")),raw)
                except BaseException as secondary:
                    print("Timing-only native diagnostics custody error: "+type(secondary).__name__,flush=True)
            need(valid,"owned timing-only stage failed: "+name)
            return streams[0]

    def together(a, b):
        # Both child commands use the same immutable causal family and distinct
        # affinity masks; a non-command failure also cancels the surviving peer.
        def guarded(action):
            try:
                return action()
            except BaseException as exc:
                family.fail("parallel-arm", "fixture", type(exc).__name__)
                cause=family.first_fault
                first_fault(cause.command,cause.phase)
                raise
        with ThreadPoolExecutor(max_workers=2) as pool:
            aa, bb_ = pool.submit(guarded, a), pool.submit(guarded, b)
            return aa.result(), bb_.result()

    def find(tool):
        hit = shutil.which(tool)
        need(hit, "missing stock build tool: "+tool)
        return normal(Path(hit).resolve(strict=True))

    source_end = min(m + 60, owner.work_end - 250)
    git = find("git.exe")
    def g(*args):
        return call(0, "checked-git-"+args[0], (git, *args), source_end).decode().strip()
    head = identity["head_sha"]
    state["stage"]="source"
    tree = g("rev-parse", "HEAD^{tree}")
    need(g("rev-parse", "HEAD") == head and g("rev-list", "--parents", "-n1", "HEAD") == head+" "+CARRY
         and tree == clock["source_tree"]
         and g("status", "--porcelain", "--untracked-files=no") == ""
         and g("rev-parse", "HEAD:"+WORKFLOW) == WORKFLOW_SHA
         and g("rev-parse", "refs/remotes/origin/main") == BASE
         and set(g("diff", "--name-only", "--no-renames", CARRY, head).splitlines()) == FILES,
         "exact review-child, tree, workflow or fixture roster differs")
    inputs = work/"source"
    inputs.mkdir()
    for name, golden in SOURCE.items():
        raw = call(0,"tracked-source-"+name,(git,"cat-file","blob","HEAD:"+HOME+name),source_end)
        need(0 < len(raw) <= 16384 and sha256(raw).hexdigest() == golden, "authored neutral source bytes differ")
        with (inputs/name).open("xb") as stream:
            stream.write(raw)

    # No semantic identity/graph read or NW02 executable was called in S.
    native = compiler._active_windows_digest_tools()
    need(native is not None, "foreign pinned MSVC or SDK inputs")
    cl, link, _, _, sdk_version, *_ = native
    tools = {name: find(name + ".exe") for name in ("cmake", "ninja", "dxc", "rc")}
    interpreter=normal(Path(sys.executable).resolve(strict=True))
    tools.update(cl=normal(cl),link=normal(link),python=interpreter)
    rc = (Path(os.environ["WindowsSdkDir"])/"bin"/sdk_version/"x64/rc.exe").resolve(strict=True)
    need(tools["rc"] == rc, "foreign pinned x64 RC")
    prov = json.loads(read(rt/"nw01-bootstrap-provenance.json", 256*1024))
    need(str(prov["schema_version"]) == "1" and prov["source_commit"] == head,
         "foreign stock bootstrap provenance")
    for label, key in (("MSVC/Windows SDK","cl"), ("CMake","cmake"), ("Ninja","ninja"), ("DXC","dxc")):
        need(Path(prov["tools"][label]["executable"]).resolve(strict=True) == tools[key],
             "active tool differs from stock bootstrap provenance")
    need(Path(prov["tools"]["MSVC/Windows SDK"]["linker_executable"]).resolve(strict=True)==tools["link"],
         "active linker differs from stock bootstrap provenance")
    dxc_runtime={"dxc":tools["dxc"],**{name:normal(tools["dxc"].parent/name)
                                          for name in ("dxcompiler.dll","dxil.dll")}}
    need(len(set(dxc_runtime.values()))==3,"aliased compiler/sibling runtime inputs")
    archive_proof=official_dxc_zip(root,rt,prov,dxc_runtime)
    all_tools={**tools,**{n:p for n,p in dxc_runtime.items() if n!="dxc"}}
    need(prov["visual_studio"]["windows_sdk_version"]==sdk_version,"stock SDK provenance version differs")
    initial_sdk_paths=sdk_pins(sdk_version)
    initial_sdk=sealed_facts(initial_sdk_paths)
    bootstrap_digest=sha256(read(rt/"nw01-bootstrap-provenance.json",256*1024)).hexdigest()
    initial_tools=sealed_facts(all_tools)
    initial_python=python_chain()
    finish_phase("source",source_end)
    state["stage"]="configure"
    configure_end=start_phase("configure",75,175)
    cmake = tools["cmake"]
    runtime,probe,studio=(work/x for x in ("runtime","probe","studio"))
    for build in (runtime,probe,studio):
        q = build/".cmake/api/v1/query"
        q.mkdir(parents=True)
        (q/"codemodel-v2").touch(exist_ok=False)
        (q/"toolchains-v1").touch(exist_ok=False)
    root_config = [cmake, "--preset", "nw07-release", "-B", runtime, "-DNW_BUILD_AUDIO=ON",
        "-DNW_CI_FAST_BUILD=OFF", "-DNW_ENABLE_DLSS=OFF", "-DNW_FILM_ASSETS=",
        "-DNW06_COMPILE_GPU_INITIALIZATION=ON", "-DNW06_COMPILE_INDEXED_INSTANCED_INDIRECT=ON",
        "-DCMAKE_PROJECT_TOP_LEVEL_INCLUDES="+(fixture/"inject.cmake").as_posix(),
        "-DNW295_MODE=neutral-static-v1", "-DNW295_SOURCE="+root.as_posix(),
        "-DNW295_BINARY="+runtime.as_posix(), "-DNW295_WORK="+work.as_posix(),
        "-DNW_DXC_EXECUTABLE="+tools["dxc"].as_posix(), "-DCMAKE_RC_COMPILER="+tools["rc"].as_posix()]
    probe_config = [cmake, "-S", root/"src/nw11", "-B", probe, "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release",
                    "-DCMAKE_CXX_COMPILER="+cl.as_posix(),
                    "-DPython3_EXECUTABLE:FILEPATH="+interpreter.as_posix(),
                    "-DNW11_DXC_EXECUTABLE:FILEPATH="+tools["dxc"].as_posix()]
    together(lambda:call(0,"configure-common",root_config,configure_end),
             lambda:call(1,"configure-stock-nw11",probe_config,configure_end))
    root_configured=configured_inputs(runtime,root,tools,"MinSizeRel","root")
    probe_configured=configured_inputs(probe,root/"src/nw11",tools,"Release","probe")
    meter.snapshot()
    finish_phase("configure",configure_end)
    state["stage"]="build"
    build_end=start_phase("build",150,25)

    def build(lane, name, directory, *targets):
        return call(lane, name, (cmake, "--build", directory, "--parallel", "2", "--target", *targets), build_end)

    together(lambda:build(0,"build-verified-nw02-and-headers",runtime,"nw_graph_cli","nw_offline_shaders","nw_offline_display_shader"),
             lambda:build(1,"build-stock-nw11",probe,"nw11_capability_probe"))
    outputs=fixed_outputs(work)
    producer=sealed_facts({k:outputs[k] for k in ("nw02","nw11")})
    private_json(work/"verified-producer.json",{"nw02":producer["nw02"],"python":initial_python,
                                               "dxc":{n:initial_tools[n] for n in dxc_runtime}})
    headers = ("compute_fixture_dxil.h", "display_fixture_dxil.h")
    header_hashes = {name: sha256(read(runtime/"shaders/generated"/name, 8*1024**2)).hexdigest()
                     for name in headers}
    meter.snapshot()
    studio_config = [cmake, "-S", root/"src/studio", "-B", studio, "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release",
        "-DCMAKE_TOOLCHAIN_FILE="+(root/"cmake/toolchains/msvc-x64.cmake").as_posix(),
        "-DNW_STUDIO_ROOT="+root.as_posix(), "-DNW_BUILD_PROFILE=release",
        "-DNW_STUDIO_RUNTIME_BUILD_DIR="+runtime.as_posix(),
        "-DNW_ENFORCE_PINNED_TOOLCHAIN=ON", "-DNW_CI_FAST_BUILD=OFF", "-DNW_ENABLE_DLSS=OFF",
        "-DPython3_EXECUTABLE:FILEPATH="+interpreter.as_posix()]
    args = (interpreter, "-I", "-S", "-B", fixture/"assets.py")
    def root_leaves():
        call(0, "real-nw02-and-two-release-dxc-exports", (*args, "export", root, work, tools["dxc"]), build_end)
        meter.snapshot()
        return build(0,"link-two-package-bound-leaves",runtime, *("nw295_neutral_film_"+n for n in TWO_ARM))
    def genuine_studio():
        call(1,"configure-genuine-studio-from-root-headers",studio_config,build_end)
        actual=configured_inputs(studio,root/"src/studio",tools,"Release","studio")
        build(1,"build-genuine-studio-and-overlay",studio,"nodewerk-studio-preview")
        return actual
    _,studio_configured=together(root_leaves,genuine_studio)
    finish_phase("build",build_end)
    state["stage"]="readback"
    verify_end=start_phase("readback",25,0)
    expected_outputs=sealed_facts(outputs)
    need(all(expected_outputs[k]==v for k,v in producer.items()),"retired NW02/NW11 producer bytes changed")
    measured = json.loads(call(0, "static-only-seal", (*args, "inspect", root, work, tools["dxc"]), verify_end))
    need(all(sha256(read(runtime/"shaders/generated"/name, 8*1024**2)).hexdigest()==header_hashes[name]
             for name in headers) and initial_tools==sealed_facts(all_tools) and initial_python==python_chain()
             and expected_outputs==sealed_facts(outputs)
             and all(all(measured[k][n]==v for n,v in fact.items()) for k,fact in expected_outputs.items()),
         "verified tools, active Python, root headers or original native outputs changed")
    need(all(r["retired"] and r["state"] == "succeeded" and r["exit"] == 0 for r in records)
         and time.monotonic() < verify_end, "failed same-owner static seal")
    need((root_configured,probe_configured,studio_configured)==
         (configured_inputs(runtime,root,tools,"MinSizeRel","root"),
          configured_inputs(probe,root/"src/nw11",tools,"Release","probe"),
          configured_inputs(studio,root/"src/studio",tools,"Release","studio")) and
         sdk_pins(sdk_version)==initial_sdk_paths and sealed_facts(initial_sdk_paths)==initial_sdk and
         sha256(read(rt/"nw01-bootstrap-provenance.json",256*1024)).hexdigest()==bootstrap_digest
         and official_dxc_zip(root,rt,prov,dxc_runtime)==archive_proof,
         "CMake selected inputs, SDK or original official archive provenance changed during timing")
    leaf_facts={}
    for arm in TWO_ARM:
        original=measured["modes"][arm]
        leaf_facts[arm]={k:original[k] for k in ("package","pe","object","resource","score")}
        leaf_facts[arm]["typed_owner_count"]=len(original["typed"])
        leaf_facts[arm]["cues"]=len(original["cue"])
        # No shader code, shader slot byte digests, files, or loaded-DLL
        # assertion is a deliverable of this timing-only witness.
    need(leaf_facts["ordinary"]["typed_owner_count"]==0 and leaf_facts["rgt1"]["typed_owner_count"]==4,
         "foreign typed-vs-ordinary timing pair")
    user_100ns=sum(r["cpu"]["user_100ns"] for r in records)
    kernel_100ns=sum(r["cpu"]["kernel_100ns"] for r in records)
    finish_phase("readback",verify_end)
    receipt=dict(schema=ROLE+"-candidate-v1",status="candidate-not-pass",qualifies=False,
        role=ROLE,selected=NODE,claims=["timing-only","two-package-owned-native-leaves","no-loaded-module-or-validator-proof",
                                      "no-IR-equivalence","no-executable-verified-by-running","no-qualification"],
        identity={**identity,"tree":tree,"work_ref":os.environ["GITHUB_WORKFLOW_REF"],
                  "workflow_sha":os.environ["GITHUB_WORKFLOW_SHA"]},sources=SOURCE,clock=clock,
        metadata=state["metadata"],job_started_lower_utc=started,elapsed_at_native=u-started+(native_now-m),
        effective_masks=list(meter.masks),witnesses=records,resources=meter.samples,
        wall=dict(phases=phase_times,stock_elapsed_before_native_is_in_attempt_clock=True,
            build_critical_path_seconds=round(
            phase_times["build"]["end"]-phase_times["build"]["start"],6),
            readback_end_pending_original_fsync_marker=True),
        cpu=dict(owned_native_job_user_100ns=user_100ns,owned_native_job_kernel_100ns=kernel_100ns,
                 scope="sum of assigned-and-retired source/configure/build/readback Jobs; preassignment bootstrap, parent work, stock setup, metadata and outer upload are not Job CPU and remain charged as wall; not full-runner CPU"),
        static_leaf_facts=leaf_facts,verified_native_outputs=expected_outputs,
        configured={"root":root_configured,"probe":probe_configured,"studio":studio_configured},
        installed_tool_facts=initial_tools,official_dxc_zip=archive_proof,
        sdk_first_match_facts=initial_sdk,stock_bootstrap_sha256=bootstrap_digest,
        python_chain=initial_python,root_headers=header_hashes)
    out=output_evidence(root)
    need(time.monotonic()<verify_end,"late before timing-only candidate record")
    path=out/"nw295-neutral-timing-only.candidate.json"
    private_json(path,receipt)
    original=sha256(read(path,128*1024)).hexdigest()
    sealed_at=elapsed()
    need(time.monotonic()<verify_end,"late after timing-only candidate fsync (never PASS without external join)")
    # This separate bounded log record is joined with original uploaded bytes
    # by the external receiver; it accounts for candidate sync/close/readback.
    print(json.dumps(dict(role=ROLE,seal="candidate-not-pass",candidate_sha256=original,
         post_metadata_wall_through_candidate_fsync=sealed_at,
         readback_wall_through_candidate_fsync=round(sealed_at-phase_times["readback"]["start"],6)),
         sort_keys=True,separators=(",",":")),flush=True)
    need(time.monotonic()<verify_end,"late timing-only original seal closure")
