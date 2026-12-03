"""Stage PR #70's sealed UHD playback capture or historical opt-in probe."""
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
import nw21_pre_height_probe as height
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


def begin_delivery(head,*,pre_height):
    if not re.fullmatch('[a-f0-9]{40}',head): raise ValueError('invalid public PR head')
    checkout=git('rev-parse','HEAD');tree=git('rev-parse','HEAD^{tree}')
    if git('rev-parse',head+'^{tree}')!=tree:
        raise ValueError('planned merge tree differs from the public PR head; cannot bind existing exports')
    shipping=nw21_shipping_identity.verify(ROOT/'build',pre_height=pre_height)
    out=ROOT/'build/cube-probe-delivery'
    out.mkdir(parents=True,exist_ok=False)
    timings=[]
    def run(label,*args,capture=False):
        start=time.monotonic()
        result=subprocess.run(args,cwd=ROOT,check=True,stdout=subprocess.PIPE if capture else None,
                              text=capture)
        timings.append({'stage':label,'seconds':round(time.monotonic()-start,3)})
        return result.stdout if capture else None
    # Verify the shipping executable before building a separate sibling
    # that embeds its exact ordinary package and opt-in DXIL deltas.
    package=(ROOT/'build/cube-assets-2160p/the_cube.nwp').read_bytes()
    package_sha=hashlib.sha256(package).hexdigest()
    exe=sealed_uhd_player(ROOT/'build',package)
    receipt=run('verify-shipping-uhd',exe,'--verify-assets',capture=True)
    if ('NW21_PROFILE=3840x2160' not in receipt or 'NW20_VERIFIED_CUES=15' not in receipt or
        f'NW20_PACKAGE_SHA256={package_sha}' not in receipt or
        f'NW20_AUDIO_FORMAT=NWAS4 NW20_SCORE_SHA256={shipping["score_sha256"]}' not in receipt):
        raise ValueError('missing ordinary UHD player or audio identity')
    (out/'the-cube.identity.txt').write_text(receipt,encoding='utf-8')
    bindings={'schema':1,'pr':70,'pr_head':head,'checkout':checkout,'tree':tree,
              'shipping_identity':shipping,'physical_run':False}
    return out,run,timings,bindings,package,package_sha,exe


def publish_delivery(out,run,timings,receipt,readme):
    script='run-nw21-probes.ps1'
    # Real child-process/ZIP regression with Windows PowerShell 5.1.
    run('winps-5.1-child-regression','powershell.exe','-NoProfile','-NonInteractive',
        '-ExecutionPolicy','Bypass','-File','tests/nw21_probe_process_smoke.ps1')
    shutil.copyfile(ROOT/'tools'/script,out/script)
    shutil.copyfile(ROOT/'docs/nw20'/readme,out/'README.md')
    receipt.update(script_sha256=sha(out/script),durations_seconds=timings)
    (out/'build-receipt.json').write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(receipt),flush=True)


def build_playback(head):
    out,run,timings,receipt,_package,package_sha,exe=begin_delivery(head,pre_height=True)
    delivered=out/cube_delivery.PLAYER
    shutil.copyfile(exe,delivered)
    if sha(delivered)!=sha(exe):
        raise ValueError('ordinary UHD executable changed during staging')
    profiles={'2160p':{'production_nwp_sha256':package_sha,'shipping_exe_sha256':sha(delivered)}}
    receipt.update(scope='ordinary_uhd_playback',profiles=profiles)
    publish_delivery(out,run,timings,receipt,'nw21-ordinary-playback.md')


def build_probe(head,dxc):
    out,run,timings,receipt,package,package_sha,_exe=begin_delivery(head,pre_height=False)
    assets=ROOT/'build/cube-assets-2160p'
    start=time.monotonic()
    heights=height.prepare(assets,assets/'nw21_probe_variants.h',dxc)
    timings.append({'stage':'compile-height-deltas','seconds':round(time.monotonic()-start,3)})
    target='nw_cube_probe_2160p'
    run('configure-optional','cmake','--preset','nw07-release','-DNW_ENFORCE_PINNED_TOOLCHAIN=ON',
        '-DNW_BUILD_AUDIO=ON',f'-DNW21_PROBE_2160P={assets.as_posix()}')
    run('link-optional','cmake','--build','--preset','nw07-release','--target',target,'--parallel','2')
    probe=ROOT/'build/nw07-release'/(target+'.exe')
    if cube_delivery.embedded_package(probe.read_bytes())!=package:
        raise ValueError('probe did not embed the exact physically played ordinary NWP')
    linked=run('verify-probe-assets',probe,'--verify-probe-assets',capture=True)
    if ('NW21_PROBE_ASSETS=verified hardware:not_run' not in linked or linked.count('NW21_SHADER_DELTA=')!=8 or
        f'baseline_package_sha256:{package_sha} modified_shaders:0' not in linked):
        raise ValueError('optional shader binding receipt is incomplete')
    (out/'probe-assets.identity.txt').write_text(linked,encoding='utf-8')
    shutil.copyfile(probe,out/probe.name)
    profiles={'2160p':{'production_nwp_sha256':package_sha,'probe_exe_sha256':sha(out/probe.name)}}
    for cue in height.CUES:
        receipts=[]
        for tick in (cue.slow,cue.mid):
            witness=run(f'warp-{cue.key}-{tick}',probe,'--verify-pre-height-vertices',
                        cue.key,str(tick),'--warp',capture=True)
            pattern=rf'^NW21_HEIGHT_WITNESS=tick:{tick} vertices:4225 mismatched:0 .*software_only:1$'
            if not re.search(pattern,witness,re.M):
                raise ValueError(f'{cue.key} {tick}: exact software signed vertices did not match')
            receipts.append(witness.strip())
            print(witness,flush=True)
        heights['cues'][cue.key]['warp_vertices']=receipts
    receipt.update({'profiles':profiles,'scope':'pre_height_ab','height_probe':heights})
    publish_delivery(out,run,timings,receipt,'nw21-pre-height-profile.md')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--head',required=True)
    p.add_argument('--dxc',help='Opt in to the historical probe using exact pre-promotion assets')
    a=p.parse_args()
    if a.dxc is None:
        build_playback(a.head)
    else:
        build_probe(a.head,a.dxc)
