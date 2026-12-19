"""Portable candidate-only qualification controls; no Windows/CI/GPU/DXC runtime proof."""

import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
fx=runpy.run_path(str(Path(__file__).with_name("replay_control.py")))
import film_local as packet
import film_local_delivery as delivery
import nw03_compiler as compiler
import nw20_composition as composition
import nw20_whole_film as whole
import production_distribution as production
import retained_v12_delivery as replay

def rejected(call,text):
    try:
        call()
    except ValueError as exc:
        assert text in str(exc),str(exc)
    else:
        raise AssertionError("incorrectly admitted: "+text)

def test(corpus,work):
    expires=time.monotonic()+120
    source=work/"owner repo"
    staged=work/"qualification packet"
    source.mkdir()
    staged.mkdir()
    track=delivery.tracked(qualification=True)
    assert set(track)-set(delivery.tracked())=={"tools/"+packet.CANDIDATE_HELPER}
    for path in track.values():
        dest=source/path
        dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(ROOT/path,dest)
    def git(*args):
        return subprocess.check_output(["git","-C",str(source),*args],timeout=10)
    git("init","-q")
    git("-c","core.autocrlf=false","add",".")
    git("-c","user.name=Neutral","-c","user.email=neutral@example.invalid","commit","-qm","neutral helper closure")
    revision=git("rev-parse","HEAD").decode().strip()
    with patch.object(delivery,"ROOT",source):
        closure=delivery.qualification_helper_roster(staged,revision,expires,stage=True)
        assert closure==delivery.qualification_helper_roster(staged,revision,expires)
        member=staged/closure["decoder"]["path"]
        raw=member.read_bytes()
        member.write_bytes(raw[:-1]+b"x")
        rejected(lambda: delivery.qualification_helper_roster(staged,revision,expires),"differs from Git")
        member.write_bytes(raw)
        rejected(lambda: delivery.qualification_helper_roster(staged,"0"*40,expires),"invalid candidate Git helper")
    for path in ("python.exe","python312.dll","Lib/os.py","Lib/encodings/__init__.py","Lib/json/__init__.py","DLLs/_test.pyd"):
        packet.shared.copy_member(staged,"python/"+path,("neutral marker "+path).encode())
    packet.candidate_startup_manifest(staged,expires,staged=True)
    packet.shared.copy_member(staged,packet.CANDIDATE_PTH,packet.CANDIDATE_PTH_BYTES)
    claim=dict(closure,runtime=packet.candidate_startup_manifest(staged,expires))
    def info():
        return {"files":packet.files(staged,packet.INDEX,expires)}
    assert packet.candidate_packet_facts(staged,info(),{"candidate_startup":claim},expires,expected=True)
    rejected(lambda: packet.candidate_packet_facts(staged,info(),{},expires,expected=True),"missing candidate")
    rejected(lambda: packet.candidate_packet_facts(staged,info(),{"candidate_startup":claim},expires,expected=False),"missing candidate")
    pth=staged/packet.CANDIDATE_PTH
    for raw in (b"C:/unsafe\r\n",b"import site",b"Lib\r\n.\r\n",b"A"*4096):
        pth.write_bytes(raw)
        rejected(lambda: packet.candidate_startup_manifest(staged,expires),"candidate")
    pth.write_bytes(packet.CANDIDATE_PTH_BYTES)
    for name in ("python._pth","Lib/fake.pth","Lib/sitecustomize.py","Lib/usercustomize/__init__.py",
                 "Lib/site-packages/package.py","python312.zip","pyvenv.cfg","Lib/__pycache__/bad.pyc"):
        path=staged/"python"/name
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(b"neutral sentinel, never executable")
        rejected(lambda: packet.candidate_startup_manifest(staged,expires),"candidate")
        path.unlink()
    # Exercise the actual independent collector verifier with internally
    # consistent indexes, not a deliberately wrong outer hash or file roster.
    legacy={"files":[{"path":"python/python.exe"}]}
    assert packet.candidate_packet_facts(staged,legacy,{},expires) is False
    source_rows={"source":revision}
    candidate={"pr":"299","source_ref":delivery.RGT1_REF}
    facts_path=staged/"provenance/build.json"
    facts_path.parent.mkdir()
    index_path=staged/packet.INDEX

    def resealed_failure(production_scope, facts, *, expected=None):
        facts_path.write_bytes(production.encode(facts))
        doc=dict(schema=packet.SCHEMA,role="offline-handoff",repository="Bateriusz/nodewerk",
                 source=revision,tree="1"*40,plan_id="2"*64,workflow=".github/workflows/rtx-artifacts.yml",
                 run="1",attempt="1",production=production_scope,pair=packet.PAIR,demos=[],
                 build=packet.sha(facts_path),files=packet.files(staged,packet.INDEX,expires))
        index_path.write_bytes(production.encode(doc))
        rejected(lambda: packet.verify(staged,packet.sha(index_path),expires,expected_candidate=expected),
                 "missing candidate runtime/helper closure")
        index_path.unlink()
        facts_path.unlink()

    member.unlink()
    resealed_failure({}, {})                          # Sole exact reserved startup path.
    twin=staged/"python/Python312._PTH"
    pth.rename(twin)
    resealed_failure({}, {})                          # Case-variant startup path.
    twin.unlink()
    resealed_failure(candidate, {})                   # Sole strict campaign tuple.
    resealed_failure({}, {}, expected=True)           # Independent trusted expectation.
    resealed_failure({}, {"candidate_startup":None})    # Marker present, not a legacy waiver.
    member.write_bytes((ROOT/"tools"/packet.CANDIDATE_HELPER).read_bytes())
    pth.write_bytes(packet.CANDIDATE_PTH_BYTES)
    env=dict(GITHUB_ACTIONS="true",GITHUB_EVENT_NAME="workflow_dispatch",GITHUB_SHA=revision,
             GITHUB_REF=delivery.RGT1_REF,GITHUB_WORKFLOW_REF=f"{delivery.REPOSITORY}/{delivery.WORKFLOW}@{delivery.RGT1_REF}")
    assert delivery.qualification_rgt1(source_rows,{"pr":"290","source_ref":delivery.RGT1_REF}) is False
    assert delivery.qualification_rgt1(source_rows,dict(candidate,source_ref="refs/heads/main")) is False
    with patch.dict(os.environ,env,clear=True),patch.object(delivery,"require_candidate_worker") as check:
        assert delivery.qualification_rgt1(source_rows,candidate)
        check.assert_called_once_with(source_rows,candidate)
        for key in env:
            with patch.dict(os.environ,{key:"foreign"}):
                rejected(lambda: delivery.qualification_rgt1(source_rows,candidate),"exact hosted")
    assert not hasattr(production, "_LINKED_RGT1_ENABLED")
    assert production.verify_film.__kwdefaults__.keys()=={"archive","sampled_remaining","expires","replay_authority"}

    for name,pin in fx["PINS"].items():
        assert fx["digest"]((corpus/name).read_bytes())==pin,name
    # Portable closed-roster import proof with actual RGT1 reader. It is not packed Windows CPython/PS.
    decoder="""import sys, importlib.util
from pathlib import Path
from types import ModuleType
root=Path(sys.argv[1]).resolve()
spec=importlib.util.spec_from_file_location('film_local',root/'tools'/'film_local.py')
film_local=importlib.util.module_from_spec(spec)
sys.modules[spec.name]=film_local
spec.loader.exec_module(film_local)
import nwp_package
mode=sys.argv[3]
key='nw06_retained_procedural_tables'
if mode=='typed':
    # The prefix below comes from the real collector and NW-13 module
    # imports, no artificial duplicate prepended by this harness.
    paths=[str(root/path) for path in ('tools','tools/ci','python/Lib','python/DLLs')]
    assert sys.path[:4]==[paths[0],paths[0],paths[0],paths[1]],sys.path
    win_path=sys.path[:4]+paths[2:]
    actual_path,actual_exe,actual_version=sys.path,sys.executable,sys.version_info
    try:
        # Model only Windows executable/version/search-tail on Linux;
        # isolation flags, collector mutations and all import origin checks are real.
        sys.path=win_path
        sys.executable=str(root/'python/python.exe')
        sys.version_info=(3,12,16)
        assert film_local.verify_candidate_environment(root)==(key,root/'tools'/f'{key}.py')
        def rejects(paths,reason):
            sys.path=paths
            try:
                film_local.verify_candidate_environment(root)
            except ValueError as exc:
                assert reason in str(exc),str(exc)
            else:
                raise AssertionError('foreign subprocess path accepted')
        for bad in ([str(Path.cwd()),*win_path],['',*win_path],
                    [win_path[0],win_path[3],win_path[1],win_path[2],*win_path[4:]],
                    [win_path[0],*win_path],[*win_path,win_path[-1]], [*win_path,str(root/'python/new-root')]):
            rejects(bad,'outside its exact bundled roots')
        foreign=ModuleType(key)
        foreign.__spec__=importlib.util.spec_from_file_location(key,Path.cwd()/f'{key}.py')
        sys.modules[key]=foreign
        try:
            rejects(win_path,'decoder resolves outside its packet')
        finally:
            del sys.modules[key]
    finally:
        sys.path,sys.executable,sys.version_info=actual_path,actual_exe,actual_version
raw=Path(sys.argv[2]).read_bytes()
result=nwp_package.decode_package(raw,allow_dev=True)
if mode in ('typed','decode-only'):
    assert key in sys.modules
    assert Path(sys.modules[key].__file__).resolve()==root/'tools'/f'{key}.py'
else:
    assert key not in sys.modules
"""
    poison=work/"unrelated cwd"
    poison.mkdir()
    (poison/packet.CANDIDATE_HELPER).write_text("raise RuntimeError('imported poison')")
    def unpacked_decode(name,mode):
        return subprocess.run([sys.executable,"-I","-B","-S","-c",decoder,str(staged),str(corpus/name),mode],
            env={**os.environ,"PYTHONPATH":str(poison)},cwd=poison,capture_output=True,timeout=20)
    trial=unpacked_decode("linked-typed.nwp","typed")
    assert trial.returncode==0,trial.stderr.decode()
    member.unlink()
    assert unpacked_decode("legacy.nwp","legacy").returncode==0
    absent=unpacked_decode("linked-typed.nwp","decode-only")
    assert absent.returncode!=0 and b"typed geometry table decoder is not installed" in absent.stderr

    os.environ["NODEWERK_NW03_TEST_DIGEST"]="1"
    compiler._NW02_DIGEST_BINARY=False
    document=compiler.load_graph(corpus/"linked/master.nwgraph")
    film=composition.read(document)
    size=whole.RENDER_PROFILES["1080p"]
    atlas=whole.overlay_atlas(film,size)
    old=whole.lower_program(document,film,atlas,size)
    qualified=whole._candidate_lowering(document,film,atlas,size)
    independent=replay.lower_current(document,film,atlas,size)
    assert qualified==independent and sum(s.entry_point=="RetainedV12ProceduralGeometryTableCS" for s in qualified[5])==4
    assert sum(s.entry_point=="RetainedV12ProceduralGeometryCS" for s in old[5])==4
    assert [s.hlsl_sha256 for s in old[5] if s.entry_point!="RetainedV12ProceduralGeometryCS"]==[
        s.hlsl_sha256 for s in qualified[5] if s.entry_point!="RetainedV12ProceduralGeometryTableCS"]
    rejected(lambda: whole._candidate_lowering(document,film,atlas,(2560,1440)),"FHD build only")
    ps=(ROOT/"tools/run-local.ps1").read_text()
    before,spawn=ps.split("Start-Process -FilePath $python",1)
    assert len(spawn)>0 and "Start-Process" not in before.splitlines()[-2]
    assert "$hasReservedPolicy = @($doc.files | Where-Object { $_.path -ieq $policy })" in before
    assert "$candidateRequired = $RequireCandidateStartup -or $hasExtra -or $hasReservedPolicy -or $hasCampaign" in before
    assert "if ($candidateRequired -or $hasCandidateFact)" in before
    assert "if (!$hasExtra -or !$hasCandidateFact) { throw 'Missing candidate startup policy/helper' }" in before
    assert "$relative -cne $policy" in before and "TGliDQpETExzDQo=" in before and "$nativeArgs += '-S'" in before
    print("candidate portable controls PASS: real isolated collector bootstrap + approved duplicates and 7 origin/path negatives; 5 resealed downgrade negatives, ordinary legacy unchanged; compiler source and 4 typed slots; PowerShell guard is source-readback only")

if __name__=="__main__":
    corpus=Path(sys.argv[1]).resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="nw295-candidate-") as directory:
        test(corpus,Path(directory))

