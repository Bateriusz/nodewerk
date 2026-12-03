"""Build PR #70's optional physical probe artifact; never run/present a frame in CI."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
HEIGHTS=(1080,1440,2160)


def sha(path):
    with path.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()


def git(*args):
    return subprocess.check_output(['git',*args],cwd=ROOT,text=True).strip()


def build(head,dxc):
    if not re.fullmatch('[a-f0-9]{40}',head): raise ValueError('invalid public PR head')
    checkout=git('rev-parse','HEAD');tree=git('rev-parse','HEAD^{tree}')
    if git('rev-parse',head+'^{tree}')!=tree:
        raise ValueError('planned merge tree differs from the public PR head; cannot bind existing exports')
    temp=ROOT/'build/cube-probe-build'
    out=ROOT/'build/cube-probe-delivery'
    out.mkdir(parents=True,exist_ok=False)
    profiles={}; cmake=[]; targets=[]; timings=[]
    def run(label,*args,capture=False):
        start=time.monotonic()
        result=subprocess.run(args,cwd=ROOT,check=True,stdout=subprocess.PIPE if capture else None,
                              text=capture)
        timings.append({'stage':label,'seconds':round(time.monotonic()-start,3)})
        return result.stdout if capture else None
    for h in HEIGHTS:
        prof=f'{h}p';assets=ROOT/f'build/cube-assets-{prof}';ao=temp/prof
        # The QHD baseline intentionally restores the old AO filter in c_pre_d
        # while the ordinary seal remains the corrected fractional-tap artifact.
        run('ao-'+prof,sys.executable,'tools/nw21_ssao_probe.py','prepare','--profile',prof,
            '--assets',assets,'--output',ao,'--dxc',dxc)
        diag=ao/'baseline'
        run('primary-'+prof,sys.executable,'tools/nw21_primary_diagnostic.py','--assets',diag,
            '--header',diag/'nw21_probe_variants.h','--ao-dir',ao,'--dxc',dxc)
        cmake.append(f'-DNW21_PROBE_{h}P={diag.as_posix()}')
        targets.append('nw_cube_probe_'+prof)
        profiles[prof]={'production_nwp_sha256':sha(assets/'the_cube.nwp'),
                        'diagnostic_baseline_nwp_sha256':sha(diag/'the_cube.nwp')}
    run('configure','cmake','--preset','nw07-release','-DNW_ENFORCE_PINNED_TOOLCHAIN=ON','-DNW_BUILD_AUDIO=ON',*cmake)
    run('link','cmake','--build','--preset','nw07-release','--target',*targets,'--parallel','2')
    for h,target in zip(HEIGHTS,targets,strict=True):
        exe=ROOT/'build/nw07-release'/(target+'.exe')
        receipt=run('verify-deltas-'+str(h),exe,'--verify-probe-assets',capture=True)
        if 'NW21_PROBE_ASSETS=verified hardware:not_run' not in receipt: raise ValueError('missing probe receipt')
        (out/(target+'.identity.txt')).write_text(receipt,encoding='utf-8')
        shutil.copyfile(exe,out/exe.name)
        profiles[f'{h}p']['probe_exe_sha256']=sha(out/exe.name)
    script='run-nw21-probes.ps1'
    # Parse with shipped Windows PowerShell, not a Linux approximation.
    run('parse-owner-script','powershell.exe','-NoProfile','-NonInteractive','-Command',
        "$ErrorActionPreference='Stop'; $e=$null; $t=$null; [void][Management.Automation.Language.Parser]::ParseFile((Resolve-Path 'tools/run-nw21-probes.ps1'),[ref]$t,[ref]$e); if($e.Count){throw ($e -join [Environment]::NewLine)}")
    shutil.copyfile(ROOT/'tools'/script,out/script)
    shutil.copyfile(ROOT/'docs/nw20/nw21-physical-probes.md',out/'README.md')
    shutil.copyfile(ROOT/'docs/nw20/ssao-probe.md',out/'ssao-probe.md')
    receipt={'schema':1,'pr':70,'pr_head':head,'checkout':checkout,'tree':tree,'profiles':profiles,
             'script_sha256':sha(out/script),'durations_seconds':timings,'physical_run':False}
    (out/'build-receipt.json').write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(receipt),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--head',required=True);p.add_argument('--dxc',required=True)
    a=p.parse_args();build(a.head,a.dxc)
