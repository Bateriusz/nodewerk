"""Explicit Windows only. No scene presentation, graphics device, endpoint or operator input."""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"tools"),str(ROOT/"tools/ci")]
import candidate_receipt
import film_local as local
import film_local_delivery as delivery
import focused_native_setup as focused
import debris_retained_geometry as guard
from test_film_local_device import ROW, PEER, inventory, snapshot

SELECTOR = "tests/test_ci_film_local_windows.py::test_release_and_choice_windows"


def compile_fixture(name,text,scratch,deadline):
    source = scratch/(name+".cpp")
    source.write_text(text,encoding="utf-8")
    program = scratch/(name+".exe")
    focused.setup_command(guard.Deadline(deadline,"fixture"),guard.Deadline(deadline+20,"fixture retirement"),
             ["cl.exe","/nologo","/EHsc","/std:c++20","/MT","/I"+str(ROOT/"src/nw11"),
              "/Fe:"+str(program),source,"/link","version.lib","user32.lib","gdi32.lib","dwmapi.lib","dxgi.lib"],
             cwd=scratch,log=scratch/(name+".log"),timeout=20)
    return program


def check_probe(probe,scratch,deadline):
    def invoke(path,args,code,mode=""):
        got = subprocess.run([path,*args],capture_output=True,env={**os.environ,"CASE":mode},
                             timeout=local.remaining(deadline,10))
        assert got.returncode == code, (args,mode,got.returncode,got.stderr)
        return got.stdout

    flag = local.device.INVENTORY_FLAG
    local.device.inventory(local.shared.json_object(invoke(probe,[flag],0)))
    assert local.shared.json_object(invoke(probe,["--self-check"],0))["status"]=="self_check_ok"
    for extra in (["--self-check"],[flag],["--adapter-index","0"]):
        invoke(probe,[flag,*extra],2)

    # Replace *only* factory calls in a separate build of the actual CLI.
    # No COM objects exist in this variant. Calling D3D12 terminates it with 97.
    text = (ROOT/"src/nw11/capability_probe.cpp").read_text()
    hooks = r"""
static bool Case(const char* key) {return std::strcmp(std::getenv("CASE"),key)==0;}
static HRESULT Descriptor(DXGI_ADAPTER_DESC1& d) {
    d.VendorId=0x10de; d.DeviceId=0x1234; d.SubSysId=0xDEADBEEF;
    d.AdapterLuid.HighPart=-1; d.AdapterLuid.LowPart=42;
    return Case("description") ? E_FAIL : S_OK;
}
#define D3D12CreateDevice(...) (std::exit(97),E_FAIL)
"""
    text = text.replace("int main(int argc, char** argv) {",hooks+"\nint main(int argc, char** argv) {")
    for before,after in (("CreateDXGIFactory1(IID_PPV_ARGS(&factory))",'(Case("factory") ? E_FAIL : S_OK)'),
                         ("factory->EnumAdapters1(index, &candidate)",
                          '(Case("enum") ? E_FAIL : (index ? DXGI_ERROR_NOT_FOUND : S_OK))'),
                         ("candidate == nullptr","false"),
                         ("candidate->GetDesc1(&candidate_desc)","Descriptor(candidate_desc)")):
        assert text.count(before)==1
        text = text.replace(before,after)
    fake = compile_fixture("controlled-probe",text,scratch,deadline)
    row, = local.shared.json_object(invoke(fake,[flag],0,"good"))["adapters"]
    assert row["adapter_luid"]=="FFFFFFFF:0000002A" and row["subsystem_id"]==0xDEADBEEF
    invoke(fake,[],97,"no-device")
    for mode,stage in (("factory","CreateDXGIFactory1"),("enum","EnumAdapters1"),("description","GetDesc1")):
        error = local.shared.json_object(invoke(fake,[flag],4,mode))["initialization"]
        assert error==dict(stage=stage,status="failed",hresult="0x80004005")


def stage_fixture(packet,scratch,context,deadline):
    """Use sealed synthetic rows for PR protocol coverage. Never ship this fixture."""
    original = packet/"pair/stock/scene.nwp"
    model = local.nwp.decode_package(original.read_bytes())
    ticks = local.audio_song.decode_song(model.audio_song)["duration_ticks"]
    package_sha = local.sha(original)
    score_sha = local.shared.digest(model.audio_song)
    answer = (f"NW_FILM_ASSETS=verified cues:1 titles:0 score_end:{ticks} presentation_end:{ticks}\n"
              f"NW_FILM_PACKAGE_SHA256={package_sha} NW_FILM_SCORE_SHA256={score_sha}")
    fixture = compile_fixture("verify-only",r"""
#include <cstdio>
#include <cstring>
int main(int argc, char** argv) {
    if(argc!=2 || std::strcmp(argv[1],"--verify-assets")) return 5;
    std::puts("""+json.dumps(answer)+""");return 0;
}""",scratch,deadline)
    path = packet/"provenance/build.json"
    path.parent.mkdir()
    local.save(path,{"fixture":True, "calibration":local.source.calibration_identity(),
                     "objects":{local.source.CALIBRATION:local.source.CALIBRATION_BLOB}})
    demos = []
    for slug in local.SLUGS:
        directory = packet/"production"/slug
        fhd = directory/"FHD"
        fhd.mkdir(parents=True)
        shutil.copyfile(fixture,fhd/local.PLAYER)
        shutil.copyfile(original,fhd/"film.nwp")
        local.save(directory/"receipt.json",{"fixture":True})
        local.save(fhd/"composition.json",dict(target=slug,render_extent=[1920,1080],title_count=0,clip_count=1,
            score_end=ticks,presentation_end=ticks,clips=[dict(label="fixture",begin=0,end=ticks)],
            package_sha256=package_sha,score_sha256=score_sha,executable_sha256=local.sha(fixture),
            native_assets_verified=True))
        demos.append(local.demo(directory,slug,"a"*40))
    doc = dict(schema=local.SCHEMA,role="offline-handoff",repository=delivery.REPOSITORY,
               source=context["source_sha"],tree=context["tree"],plan_id="fixture",workflow=delivery.WORKFLOW,
               run="5",attempt="1",production={"fixture":True},pair=local.PAIR, demos=demos,
               build=local.sha(path),files=local.files(packet,local.INDEX,deadline))
    local.save(packet/local.INDEX,doc)
    return doc


# This separate fixture executes the production launcher and choice control with a
# minimal interpreter shim. No executable, scripts or data below enter the packet.
DOUBLE = r"""
import os,sys,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import collector as c
fixture = c.read(c.HERE/'fixture.json')
mode = os.environ["CASE"]
def marker(key):
    with open(os.environ["CALLS"],"a") as out: print(key,file=out)
def probe(root,dest,end,flag,*args):
    marker(flag)
    if mode=='child-exit': raise RuntimeError('exit 3')
    if flag=='--adapter-inventory':
        return fixture['inventory'].get(mode,fixture['inventory']['default'])
    answer = fixture['snapshot']
    if mode==flag: answer['adapter']['device_id']+=1
    return answer
def stop(*args):
    marker('first-frame')
    raise RuntimeError('first frame refused')
c.probe_call=probe
c.gpu.observe_physical_identity=lambda *a,**kw: {}
c.identify=lambda *a: {}
c.run_pair=stop
c.verify=lambda root,index,end:c.read(root/c.INDEX)
sys.exit(c.main())
"""


def choice_controls(scratch, packet, doc, deadline):
    folder = scratch/"PS controls with spaces"
    folder.mkdir()
    inside = folder/"sealed"
    inside.mkdir()
    shutil.copytree(packet/"tools",inside/"tools")
    shutil.copyfile(packet/"run-local.ps1",inside/"run-local.ps1")
    shim = compile_fixture("isolated-python",r"""
#include <windows.h>
#include <string>
int wmain() {
    // Preserve PowerShell's original argument quoting, including the script path.
    std::wstring command(GetCommandLineW());
    STARTUPINFOW startup{};
    startup.cb = sizeof(startup);
    PROCESS_INFORMATION process{};
    if (!CreateProcessW(LR"fixture("""+sys.executable+r""")fixture",command.data(),
         nullptr,nullptr,TRUE,0,nullptr,nullptr,&startup,&process)) return 96;
    CloseHandle(process.hThread);
    DWORD code=95;
    if (WaitForSingleObject(process.hProcess,15000)==WAIT_OBJECT_0)
        GetExitCodeProcess(process.hProcess,&code);
    else {
        TerminateProcess(process.hProcess,94);
        WaitForSingleObject(process.hProcess,1000);
    }
    CloseHandle(process.hProcess);
    return static_cast<int>(code);
}""",scratch,deadline)
    (inside/"python").mkdir()
    shutil.copyfile(shim,inside/"python/python.exe")
    tool = inside/"tools/film_local.py"
    tool.rename(tool.with_name("collector.py"))
    tool.write_text(DOUBLE)
    local.save(inside/"tools/fixture.json",dict(snapshot=snapshot(),inventory={
        "default":inventory(ROW,PEER),"trade":inventory(dict(PEER,index=0),dict(ROW,index=1)),
        "changed":inventory(dict(ROW,subsystem_id=42),PEER),"replacement":inventory(dict(PEER,index=0)),
        "duplicate":inventory(ROW,dict(ROW,index=1))}))
    local.save(inside/local.INDEX,dict(doc,files=local.files(inside,local.INDEX,deadline)))
    name = f"film-local-{doc['source']}-5-1.zip"
    archive = folder/name
    with zipfile.ZipFile(archive,"x",compression=zipfile.ZIP_DEFLATED) as z:
        for path in inside.rglob("*"):
            if path.is_file():
                z.write(path,path.relative_to(inside).as_posix())
    template = (inside/"tools/launch-template.ps1.in").read_bytes()
    pins = dict(archive=local.sha(archive),index=local.sha(inside/local.INDEX),launcher=local.sha(inside/"run-local.ps1"))
    command = candidate_receipt.local_command(template,doc["source"],5,1,pins)
    calls = folder/"calls.txt"
    script = folder/"execute.ps1"

    def run(line,mode):
        print("START Windows choice control",mode,flush=True)
        calls.unlink(missing_ok=True)
        script.write_text("$ErrorActionPreference='Stop'\nif ($PSVersionTable.PSVersion.Major -ne 5 -or $PSVersionTable.PSVersion.Minor -ne 1) { throw 'PS5.1 required' }\n"+
                          # Deliberately break module discovery in the operator command as well.
                          "$env:PSModulePath=[IO.Path]::Combine($PSScriptRoot,'unavailable-modules')\n"+
                          line+"\nexit $LASTEXITCODE\n",encoding="ascii")
        proc = subprocess.run([delivery.powershell(),"-NoProfile","-NonInteractive","-ExecutionPolicy","Bypass",
                               "-File",script],cwd=folder,capture_output=True,env=dict(os.environ,CASE=mode,CALLS=str(calls)),
                               timeout=local.remaining(deadline,20))
        lines = [text for text in proc.stdout.decode(errors="replace").splitlines() if text.startswith("& {")]
        assert proc.returncode!=0 and (proc.returncode==3)==bool(lines), (mode,proc.returncode,proc.stderr)
        print("END Windows choice control",mode,flush=True)
        return lines,calls.read_text().splitlines() if calls.exists() else []

    original,seen = run(command,"initial")
    flag = local.device.INVENTORY_FLAG
    assert seen==[flag] and len(original)==2
    indexed = original[0]
    suffix = " -AdapterIndex '0' -ExpectedAdapter '"+local.device.descriptor(ROW)+"'"
    assert indexed==command+suffix
    prior, = folder.glob("private-result-*.zip")
    before = local.sha(prior)
    assert run(indexed,"first-failure")==([],[flag,"--adapter-index","--adapter-luid","first-frame"])
    assert len(list(folder.glob("private-result-*.zip")))==2 and local.sha(prior)==before
    for case in ("trade","changed","replacement","duplicate","child-exit"):
        assert run(indexed,case)==([],[flag])
    for case in ("--adapter-index","--adapter-luid"):
        assert run(indexed,case)==([],[flag,"--adapter-index"]+([case] if case=="--adapter-luid" else []))
    for line in (indexed.replace("'0'","'-1'"),indexed.replace("'0'","'4294967296'"),
                 command+" -AdapterIndex '0'",command+suffix.split("'0'")[1],command+suffix.lower(),
                 indexed+suffix,*(indexed.replace(pin,"0"*64) for pin in pins.values())):
        assert run(line,"malformed")==([],[])
    # An occupied extraction, including a forged file, cannot become the next run's authority.
    occupied = folder/"verified-occupied"
    occupied.mkdir()
    collision = command.replace("[guid]::NewGuid().ToString('N')","'occupied'")
    assert run(collision,"occupied")==([],[])
    with zipfile.ZipFile(archive,"a") as z:
        z.writestr("foreign.py",b"extra")
    assert run(command.replace(pins["archive"],local.sha(archive)),"alias")==([],[])



@contextmanager
def focused_scratch():
    """Report the original failure even if retirement also fails."""
    directory = tempfile.TemporaryDirectory(prefix="nw114-")
    try:
        yield Path(directory.name).resolve()
    except BaseException as error:
        try:
            directory.cleanup()
        except OSError as cleanup:
            error.add_note(f"Scratch cleanup also failed: {cleanup}")
            print(f"FAIL film-local scratch cleanup: {cleanup}",flush=True)
        raise
    else:
        directory.cleanup()


def launcher_preflight(scratch,packet,deadline):
    """Run the actual packed interpreter and sealed launcher before native builds."""
    folder = scratch/"launcher preflight"
    inside = folder/"sealed runtime with spaces"
    (inside/"tools").mkdir(parents=True)
    shutil.copytree(packet/"python",inside/"python")
    shutil.copyfile(packet/"run-local.ps1",inside/"run-local.ps1")
    python = inside/"python/python.exe"
    raw = python.read_bytes()
    pe, = struct.unpack_from("<I",raw,0x3c)
    assert raw[:2]==b"MZ" and raw[pe:pe+4]==b"PE\0\0"
    machine, = struct.unpack_from("<H",raw,pe+4)
    subsystem, = struct.unpack_from("<H",raw,pe+24+68)
    assert machine==0x8664 and subsystem in (2,3)
    print(f"START launcher preflight PE machine={machine:#06x} subsystem={subsystem}",flush=True)
    # Import the real extension that was locked in the original failure.
    # The fixture cannot exit until its live stdout is observed by the parent.
    (inside/"tools/film_local.py").write_text(r"""
import _uuid,hashlib,os,sys,time
from pathlib import Path
assert sys.flags.isolated and sys.dont_write_bytecode
assert Path(os.environ['PSModulePath']).resolve() == (Path(os.environ['SystemRoot']) /
    'System32/WindowsPowerShell/v1.0/Modules').resolve()
root=Path(__file__).resolve().parents[1]
assert sys.argv[1:3]==[hashlib.sha256((root/'film-local.json').read_bytes()).hexdigest(),'0'*64]
assert len(sys.argv)==5 and 0<int(sys.argv[3])<=120000 and sys.argv[4]=='--verify-only'
code=int(os.environ['NW_FILM_TEST_EXIT'])
ack=Path(os.environ['NW_FILM_TEST_ACK'])
print('NW_FILM_LOCAL_CHILD_READY',flush=True)
end=time.monotonic()+10
while not ack.is_file():
    if time.monotonic()>=end:
        raise RuntimeError('live output was not observed')
    time.sleep(.05)
time.sleep(.25)
print(f'NW_FILM_LOCAL_CHILD_EXIT={code}',flush=True)
sys.exit(code)
""",encoding="ascii")
    local.save(inside/local.INDEX,dict(schema=local.SCHEMA,role="offline-handoff",
                                      files=local.files(inside,local.INDEX,deadline)))
    pin = local.sha(inside/local.INDEX)
    script = folder/"invoke.ps1"
    ack = folder/"ack"
    records = []
    for case,(code,stale,broken_modules) in enumerate(((0,False,False),(3,False,True),(3,True,False),(37,True,True))):
        print(f"START launcher preflight exit={code} stale={stale} broken_modules={broken_modules}",flush=True)
        ack.unlink(missing_ok=True)
        previous = ("Set-Variable -Name LASTEXITCODE -Scope Global -Value 91" if stale else
                    "Remove-Variable -Name LASTEXITCODE -Scope Global -ErrorAction SilentlyContinue")
        module_path = ("$env:PSModulePath=[IO.Path]::Combine($PSScriptRoot,'unavailable-modules')\n"
                       if broken_modules else "")
        script.write_text("$ErrorActionPreference='Stop'\n"
                          "if ($PSVersionTable.PSVersion.Major -ne 5 -or $PSVersionTable.PSVersion.Minor -ne 1) "
                          "{ throw 'PS5.1 required' }\n"+previous+"\n"+module_path+
                          "& ([IO.Path]::Combine($PSScriptRoot,'sealed runtime with spaces','run-local.ps1')) "
                          f"-ExpectedIndex '{pin}' -ExpectedArchive '{'0'*64}' -VerifyOnly\n"
                          "exit $LASTEXITCODE\n",encoding="ascii")
        log = scratch/f"launcher-preflight-{case}.log"
        end = min(deadline,time.monotonic()+75)
        child = None
        try:
            with log.open("wb") as stream:
                child = subprocess.Popen([delivery.powershell(),"-NoProfile","-NonInteractive",
                                          "-ExecutionPolicy","Bypass","-File",script],
                         cwd=folder,stdout=stream,stderr=subprocess.STDOUT,
                         env=dict(os.environ,NW_FILM_TEST_EXIT=str(code),NW_FILM_TEST_ACK=str(ack)))
                while b"NW_FILM_LOCAL_CHILD_READY" not in log.read_bytes():
                    assert child.poll() is None, ("launcher returned before live output",log.read_bytes())
                    time.sleep(min(.1,local.remaining(end)))
                assert child.poll() is None, "launcher returned before interpreter retirement"
                ack.write_bytes(b"observed")
                assert child.wait(timeout=local.remaining(end))==code, log.read_bytes()
            assert f"NW_FILM_LOCAL_CHILD_EXIT={code}".encode() in log.read_bytes(), log.read_bytes()
        except BaseException as error:
            cleanup = {}
            guard.cleanup_process(child,guard.Deadline(deadline+20,"launcher preflight cleanup"),cleanup,tree=True)
            if cleanup.get("secondary_errors"):
                error.add_note(str(cleanup["secondary_errors"]))
            print(log.read_text(errors="replace") if log.exists() else "No child log",flush=True)
            raise
        records.append(dict(exit_code=code,stale=stale,broken_modules=broken_modules,live_output=True))
        print(f"END launcher preflight exit={code} stale={stale}",flush=True)
    # No retry or ignore_errors: the actual runtime must be immediately removable.
    shutil.rmtree(folder)
    local.remaining(deadline)
    print("END launcher preflight: runtime retired and removed",flush=True)
    return dict(machine=machine,subsystem=subsystem,cases=records,retired=True)


@pytest.mark.skipif(sys.platform!="win32",reason="explicit nonrendering Release and PowerShell check")
def test_release_and_choice_windows():
    context = focused.focused_context(SELECTOR)
    started = time.monotonic()
    deadline = started+780
    output = ROOT/"build/pr-focused/evidence/film-local"
    output.mkdir(parents=True)
    record = dict(context=context,status="failed")
    try:
        with focused_scratch() as scratch:
            packet = scratch/"fixture"
            (packet/"bin").mkdir(parents=True)
            record["phase"] = "packaged Python launcher preflight"
            preflight_end = min(deadline-20,time.monotonic()+220)
            delivery.stage_helpers(packet,scratch,context["source_sha"],preflight_end)
            record["launcher_preflight"] = launcher_preflight(scratch,packet,preflight_end)
            record["phase"] = "Release setup"
            paths,tools,facts = delivery.build_tools(scratch,context["source_sha"],deadline)
            record["setup_seconds"] = facts["setup_seconds"]
            for exe,path in paths.items():
                shutil.copyfile(path,packet/"bin"/exe)
            record["phase"] = "source preparation"
            record["observer_seconds"] = delivery.prepare(scratch,tools,packet/"pair",deadline)
            start = time.monotonic()
            end = min(start+180,deadline)
            record["phase"] = "non-device sealed fixture"
            check_probe(paths[local.PROBE],scratch,end-20)
            doc = stage_fixture(packet,scratch,context,end-20)
            record["imports"] = delivery.imports(packet)
            delivery.smoke(packet,scratch,end)
            record["phase"] = "PowerShell 5.1 disambiguation"
            choice_controls(scratch,packet,doc,end-20)
            local.remaining(end-20)
            record["smoke_seconds"] = time.monotonic()-start
        local.remaining(deadline)
        record.update(status="passed",phase="complete",seconds=time.monotonic()-started)
    except Exception as error:
        record["error"] = str(error)
        print("FAIL film-local",record["phase"],flush=True)
        raise
    finally:
        local.save(output/"receipt.json",record)
