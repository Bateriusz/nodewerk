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
    # Existing unqualified packet does not adopt older PYTHON runtime markers or this extra roster.
    legacy={"files":[{"path":packet.CANDIDATE_PTH}]}
    assert packet.candidate_packet_facts(staged,legacy,{},expires) is False
    source_rows={"source":revision}
    candidate={"pr":"299","source_ref":delivery.RGT1_REF}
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
    assert production._LINKED_RGT1_ENABLED is False
    assert production.verify_film.__kwdefaults__.keys()=={"archive","sampled_remaining","expires","replay_authority"}

    for name,pin in fx["PINS"].items():
        assert fx["digest"]((corpus/name).read_bytes())==pin,name
    # Portable closed-roster import proof with actual RGT1 reader. It is not packed Windows CPython/PS.
    decoder="""import sys
from pathlib import Path
root=Path(sys.argv[1]).resolve(); sys.path[:0]=[str(root/'tools'),str(root/'tools/ci')]
import film_local, nwp_package
raw=Path(sys.argv[2]).read_bytes()
result=nwp_package.decode_package(raw,allow_dev=True)
key='nw06_retained_procedural_tables'
if sys.argv[3]=='typed':
    assert 'nw06_retained_procedural_tables' in sys.modules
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
    absent=unpacked_decode("linked-typed.nwp","typed")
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
    assert ps.index("if ($RequireCandidateStartup -or $hasExtra -or $hasCandidateFact)") < ps.index("Start-Process -FilePath $python")
    assert "TGliDQpETExzDQo=" in ps and "$nativeArgs += '-S'" in ps
    print("candidate portable controls PASS: exact Git closure and altered bytes, startup negatives, fixed dispatch eligibility, real isolated portable RGT1 decode plus missing module/legacy, 4 source-selected typed slots with unaffected HLSL identical (PowerShell ordering source-only)")

if __name__=="__main__":
    corpus=Path(sys.argv[1]).resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="nw295-candidate-") as directory:
        test(corpus,Path(directory))

