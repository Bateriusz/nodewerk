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


def begin_delivery(head,*,pre_height,output_name='cube-probe-delivery'):
    if not re.fullmatch('[a-f0-9]{40}',head): raise ValueError('invalid public PR head')
    checkout=git('rev-parse','HEAD');tree=git('rev-parse','HEAD^{tree}')
    if git('rev-parse',head+'^{tree}')!=tree:
        raise ValueError('planned merge tree differs from the public PR head; cannot bind existing exports')
    shipping=nw21_shipping_identity.verify(ROOT/'build',pre_height=pre_height)
    out=ROOT/'build'/output_name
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


def build_post_split(head,dxc):
    import nw21_post_split_probe as post

    out,run,timings,receipt,package,package_sha,_=begin_delivery(
        head,pre_height=True,output_name='cube-post-split-delivery')
    assets=ROOT/'build/cube-assets-2160p'
    start=time.monotonic()
    probes=post.prepare(assets,assets/'nw21_probe_variants.h',dxc)
    timings.append({'stage':'compile-post-split-deltas','seconds':round(time.monotonic()-start,3)})
    if probes['ordinary_package_sha256']!=package_sha or set(probes['cues'])!={'post-aa','post-ab'}:
        raise ValueError('post split receipt does not bind both cues and the ordinary UHD package')
    target='nw_cube_probe_2160p'
    run('configure-post-split','cmake','--preset','nw07-release','-DNW_ENFORCE_PINNED_TOOLCHAIN=ON',
        '-DNW_BUILD_AUDIO=ON',f'-DNW21_PROBE_2160P={assets.as_posix()}')
    run('link-post-split','cmake','--build','--preset','nw07-release','--target',target,'--parallel','2')
    probe=ROOT/'build/nw07-release'/(target+'.exe')
    if cube_delivery.embedded_package(probe.read_bytes())!=package:
        raise ValueError('post split probe did not embed the exact ordinary UHD package')
    linked=run('verify-post-split-assets',probe,'--verify-probe-assets',capture=True)
    lines=linked.splitlines()
    markers=[f'NW21_DIAGNOSTIC_VARIANT=post-baseline baseline_package_sha256:{package_sha} modified_shaders:0']
    stages=[]
    for key,cue in probes['cues'].items():
        mode=f'{key}-split'
        markers.append(f'NW21_DIAGNOSTIC_VARIANT={mode} baseline_package_sha256:{package_sha} modified_shaders:2')
        if set(cue['variants'])!={f'{mode}:1',f'{mode}:{cue["primary"]["shader"]}'}:
            raise ValueError('post split swaps only the selected primary and spare slot 1')
        for arm,record in cue['variants'].items():
            _,slot=arm.split(':')
            markers.append(f'NW21_SHADER_DELTA=id:{slot} from:{record["ordinary"]} to:{record["replacement"]}')
        for stage in cue['witness_stages']:
            for bank in stage['banks']:
                stages.append(f'NW21_POST_STAGE_PLAN=cue:{key} stage:{stage["stage"]} '
                              f'instruction:{stage["instruction"]} bank:{bank["key"]} resource:{bank["resource"]} '
                              f'offset:{bank["offset"]} width:{bank["width"]} height:{bank["height"]} '
                              f'components:{",".join(bank["components"])}')
    actual=[line for line in lines if line.startswith(('NW21_DIAGNOSTIC_VARIANT=','NW21_SHADER_DELTA='))]
    if (sorted(actual)!=sorted(markers) or
            [line for line in lines if line.startswith('NW21_POST_STAGE_PLAN=')]!=stages or
            lines.count('NW21_PROBE_ASSETS=verified hardware:not_run')!=1):
        raise ValueError('linked post split probe identities or stage bounds do not match the exact receipt')
    (out/'probe-assets.identity.txt').write_text(linked,encoding='utf-8')
    shutil.copyfile(probe,out/probe.name)
    receipt.update(scope='post_split_stage_diagnosis',post_probe=probes,previous_ordinary=post.PREVIOUS_ORDINARY,profiles={
        '2160p':{'production_nwp_sha256':package_sha,'probe_exe_sha256':sha(out/probe.name)}})
    publish_delivery(out,run,timings,receipt,'nw21-post-split-profile.md')


def post_primary_warp_result(output,cue):
    """Bind the actual software result, including exact or divergent FP32."""
    lines=output.splitlines()
    arms=[re.fullmatch(
        rf'NW21_POST_PRIMARY_ARM=mode:(post-baseline|{cue.key}-split) tick:{cue.tick} '
        r'vendor:([a-f0-9]{4}) device:([a-f0-9]{4}) driver:(.*?) '
        r'fp32_image_sha256:([a-f0-9]{64}) fp32_normals_sha256:([a-f0-9]{64})',line)
        for line in lines if line.startswith('NW21_POST_PRIMARY_ARM=')]
    if (len(arms)!=2 or not all(arms) or
            [row[1] for row in arms]!=['post-baseline',cue.key+'-split'] or
            arms[0].groups()[1:4]!=arms[1].groups()[1:4]):
        raise ValueError('missing exact ordinary/split capture or WARP adapter changed')
    components=[re.fullmatch(
        r'NW21_POST_PRIMARY_COMPONENT=name:(r|g|b|depth|nx|ny|nz) differences:(\d+) nonfinite:(\d+) '
        r'first_x:(-1|\d+) first_y:(-1|\d+) ordinary:([a-f0-9]{8}) split:([a-f0-9]{8}) max_finite_ulp:(\d+)',
        line) for line in lines if line.startswith('NW21_POST_PRIMARY_COMPONENT=')]
    if (len(components)!=7 or not all(components) or
            [row[1] for row in components]!=['r','g','b','depth','nx','ny','nz']):
        raise ValueError('incomplete raw component comparison')
    pixels=3840*128
    def component(row):
        n,nonfinite,x,y=map(int,row.groups()[1:5])
        o,s,delta=row[6],row[7],int(row[8])
        if not (n<=pixels and nonfinite<=pixels and delta<=0xffffffff and
                ((n==0 and x==y==-1 and o==s=='00000000' and delta==0) or
                 (n>0 and 0<=x<3840 and 0<=y<128 and o!=s))):
            raise ValueError('unbound component counts or first coordinate')
        return dict(channel=row[1],different=n,nonfinite=nonfinite,x=x,y=y,ordinary=o,split=s,max_ulp=delta)
    result=[component(row) for row in components]
    totals=[re.fullmatch(
        rf'NW21_POST_PRIMARY_WITNESS=software:1 cue:{cue.key.replace("post-","c_post_")} tick:{cue.tick} canvas:3840x2160 '
        r'strip:3840x128 ordinary_hits:(\d+) split_hits:(\d+) exact:([01])',line)
        for line in lines if line.startswith('NW21_POST_PRIMARY_WITNESS=')]
    exact=all(row['different']==0 for row in result)
    if (len(totals)!=1 or totals[0] is None or not 0<int(totals[0][1])<=pixels or
            not 0<=int(totals[0][2])<=pixels or bool(int(totals[0][3]))!=exact or
            (not any(row['different'] for row in result[:4]))!=(arms[0][5]==arms[1][5]) or
            (not any(row['different'] for row in result[4:]))!=(arms[0][6]==arms[1][6])):
        raise ValueError('inconsistent or vacuous WARP result')
    return dict(scope='software-primary-strip-only',cue=cue.key,tick=cue.tick,exact=exact,
                ordinary_hits=int(totals[0][1]),split_hits=int(totals[0][2]),components=result)


def run_post_primary_warp(head):
    """Run observational WARP evidence after the existing immutable ZIP upload."""
    import nw21_post_split_probe as post

    out=ROOT/'build/cube-post-split-delivery'
    receipt=json.loads((out/'build-receipt.json').read_bytes())
    probe=out/'nw_cube_probe_2160p.exe'
    if (not re.fullmatch('[a-f0-9]{40}',head) or receipt.get('pr_head')!=head or
            receipt.get('checkout')!=git('rev-parse','HEAD') or
            receipt.get('tree')!=git('rev-parse','HEAD^{tree}') or
            receipt.get('scope')!='post_split_stage_diagnosis' or
            receipt.get('previous_ordinary')!=post.PREVIOUS_ORDINARY or
            sha(probe)!=receipt['profiles']['2160p']['probe_exe_sha256']):
        raise ValueError('not the exact built c_post diagnostic')
    for cue in post.CUES:
        try:
            observation=subprocess.run([str(probe),'--probe-post-split-primary',cue.key,'--warp'],
                cwd=ROOT,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=75)
        except subprocess.TimeoutExpired as timeout:
            print(timeout.stdout or '',flush=True)
            raise RuntimeError(f'{cue.key} software witness did not complete') from timeout
        print(observation.stdout,flush=True)
        observation.check_returncode()
        report=post_primary_warp_result(observation.stdout,cue)
        print('NW21_POST_PRIMARY_WARP_RESULT='+json.dumps(report,separators=(',',':')),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--head',required=True)
    p.add_argument('--dxc',help='Opt in to the historical probe using exact pre-promotion assets')
    mode=p.add_mutually_exclusive_group()
    mode.add_argument('--post-split',action='store_true',help='Stage the two-cue diagnostic only')
    mode.add_argument('--post-primary-warp',action='store_true',help='Run a one-point software witness')
    a=p.parse_args()
    if a.post_primary_warp:
        if a.dxc is not None: p.error('--post-primary-warp uses the already sealed player')
        run_post_primary_warp(a.head)
    elif a.post_split:
        if a.dxc is None:
            p.error('--post-split requires pinned --dxc')
        build_post_split(a.head,a.dxc)
    elif a.dxc is None:
        build_playback(a.head)
    else:
        build_probe(a.head,a.dxc)
