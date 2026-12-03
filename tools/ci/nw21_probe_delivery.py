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

import nw21_shipping_identity
import nw21_break_cache

ROOT=Path(__file__).resolve().parents[2]


def sha(path):
    with path.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()


def git(*args):
    return subprocess.check_output(['git',*args],cwd=ROOT,text=True).strip()


def build(head,dxc):
    if not re.fullmatch('[a-f0-9]{40}',head): raise ValueError('invalid public PR head')
    checkout=git('rev-parse','HEAD');tree=git('rev-parse','HEAD^{tree}')
    if git('rev-parse',head+'^{tree}')!=tree:
        raise ValueError('planned merge tree differs from the public PR head; cannot bind existing exports')
    shipping=nw21_shipping_identity.verify(ROOT/'build')
    out=ROOT/'build/cube-probe-delivery'
    out.mkdir(parents=True,exist_ok=False)
    timings=[]
    def run(label,*args,capture=False):
        start=time.monotonic()
        result=subprocess.run(args,cwd=ROOT,check=True,stdout=subprocess.PIPE if capture else None,
                              text=capture)
        timings.append({'stage':label,'seconds':round(time.monotonic()-start,3)})
        return result.stdout if capture else None
    # Embed the actual shipping UHD export, not a reconstruction or swap.
    assets=ROOT/'build/cube-assets-2160p'
    package_sha=sha(assets/'the_cube.nwp')
    start=time.monotonic()
    prototype=nw21_break_cache.prepare(assets,assets/'nw21_probe_variants.h',dxc)
    timings.append({'stage':'compile-cache-deltas','seconds':round(time.monotonic()-start,3)})
    target='nw_cube_probe_2160p'
    run('configure','cmake','--preset','nw07-release','-DNW_ENFORCE_PINNED_TOOLCHAIN=ON',
        '-DNW_BUILD_AUDIO=ON',f'-DNW21_PROBE_2160P={assets.as_posix()}')
    run('link','cmake','--build','--preset','nw07-release','--target',target,'--parallel','2')
    exe=ROOT/'build/nw07-release'/(target+'.exe')
    receipt=run('verify-shipping-uhd',exe,'--verify-probe-assets',capture=True)
    if ('NW21_PROBE_ASSETS=verified hardware:not_run' not in receipt or package_sha not in receipt or
        'NW21_DIAGNOSTIC_VARIANT=break-height-cache' not in receipt or
        receipt.count('NW21_SHADER_DELTA=')!=6):
        raise ValueError('missing probe receipt')
    (out/(target+'.identity.txt')).write_text(receipt,encoding='utf-8')
    shutil.copyfile(exe,out/exe.name)
    profiles={'2160p':{'production_nwp_sha256':package_sha,'diagnostic_baseline_nwp_sha256':package_sha,
                       'probe_exe_sha256':sha(out/exe.name)}}
    warp_evidence=[]
    for arm in ('break-vertices-fast','break-vertices-precise'):
        # Runs at a single existing action tick on an explicitly software-only
        # D3D12 device. The primary witness writes only 4,225 packed rows and
        # all later dispatches are disabled; no film or hardware profile in CI.
        result=run('warp-'+arm,exe,'--probe-break-heights',arm,'4917546','--warp',capture=True)
        print(result,flush=True)
        match=re.search(r'^NW21_HEIGHT_WITNESS=tick:4917546 vertices:4225 mismatched:(\d+) .*software_only:1$',result,re.M)
        if not match or (arm.endswith('precise') and int(match.group(1))!=0):
            raise ValueError(f'{arm}: missing or unequal software D3D12 height witness')
        warp_evidence.append({'arm':arm,'mismatched_vertices':int(match.group(1))})
    prototype['warp_signed_height_witness']=warp_evidence
    script='run-nw21-probes.ps1'
    # Real child-process regression with shipped Windows PowerShell 5.1.
    run('winps-5.1-child-regression','powershell.exe','-NoProfile','-NonInteractive',
        '-ExecutionPolicy','Bypass','-File','tests/nw21_probe_process_smoke.ps1')
    shutil.copyfile(ROOT/'tools'/script,out/script)
    shutil.copyfile(ROOT/'docs/nw20/nw21-c-break-profile.md',out/'README.md')
    receipt={'schema':1,'pr':70,'pr_head':head,'checkout':checkout,'tree':tree,'profiles':profiles,'scope':'c_break_ab','prototype':prototype,
             'shipping_identity':shipping,'script_sha256':sha(out/script),'durations_seconds':timings,'physical_run':False}
    (out/'build-receipt.json').write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(receipt),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--head',required=True);p.add_argument('--dxc',required=True)
    a=p.parse_args();build(a.head,a.dxc)
