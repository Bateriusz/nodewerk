"""Stage PR #70's sealed UHD production player and its opt-in cadence collector."""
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
import cube_delivery

ROOT=Path(__file__).resolve().parents[2]


def sha(path):
    with path.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()


def git(*args):
    return subprocess.check_output(['git',*args],cwd=ROOT,text=True).strip()


def sealed_uhd_player(build_root,package):
    sealed=build_root/'cube-delivery-2160p'
    exe=sealed/'the-cube-2160p.exe'
    source=build_root/'nw07-release/nw_cube_player_2160p.exe'
    record=json.loads((sealed/cube_delivery.RECEIPT).read_bytes())
    if (record['render_profile']!='2160p' or record['render_extent']!=[3840,2160] or
        record['package_sha256']!=hashlib.sha256(package).hexdigest() or
        sha(exe)!=record['executable_sha256'] or sha(exe)!=sha(source) or
        cube_delivery.embedded_package(exe.read_bytes())!=package):
        raise ValueError('sealed UHD player does not contain the checked ordinary export')
    return exe


def build(head):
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
    # Republish the exact sealed ordinary EXE, without building a probe
    # executable or applying any diagnostic shader substitution.
    package=(ROOT/'build/cube-assets-2160p/the_cube.nwp').read_bytes()
    package_sha=hashlib.sha256(package).hexdigest()
    exe=sealed_uhd_player(ROOT/'build',package)
    receipt=run('verify-shipping-uhd',exe,'--verify-assets',capture=True)
    if ('NW21_PROFILE=3840x2160' not in receipt or 'NW20_VERIFIED_CUES=15' not in receipt or
        f'NW20_PACKAGE_SHA256={package_sha}' not in receipt or
        f'NW20_AUDIO_FORMAT=NWAS4 NW20_SCORE_SHA256={shipping["score_sha256"]}' not in receipt):
        raise ValueError('missing ordinary UHD player or audio identity')
    (out/'the-cube.identity.txt').write_text(receipt,encoding='utf-8')
    delivered=out/cube_delivery.PLAYER
    shutil.copyfile(exe,delivered)
    profiles={'2160p':{'production_nwp_sha256':package_sha,'shipping_exe_sha256':sha(delivered)}}
    script='run-nw21-probes.ps1'
    # Real child-process regression with shipped Windows PowerShell 5.1.
    run('winps-5.1-child-regression','powershell.exe','-NoProfile','-NonInteractive',
        '-ExecutionPolicy','Bypass','-File','tests/nw21_probe_process_smoke.ps1')
    shutil.copyfile(ROOT/'tools'/script,out/script)
    shutil.copyfile(ROOT/'docs/nw20/nw21-c-break-profile.md',out/'README.md')
    receipt={'schema':1,'pr':70,'pr_head':head,'checkout':checkout,'tree':tree,'profiles':profiles,'scope':'c_break_playback',
             'shipping_identity':shipping,'script_sha256':sha(out/script),'durations_seconds':timings,'physical_run':False}
    (out/'build-receipt.json').write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(receipt),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--head',required=True)
    a=p.parse_args();build(a.head)
