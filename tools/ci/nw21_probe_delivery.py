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


def ab_packet_witness():
    import nw21_post_primary_taps as taps
    return {
        'source_head':'0fcd741eeecc5a5010373a04d1e32d16c0c5409c','source_artifact_id':15818238930,
        'tick':7273384,'pixel':[8,2],'resource':2,'byte_offset':16*(2*3840+8)+12,
        'producer_shader':169,'producer_dxil':taps.PINNED['post-ab'][169],
        'fused_depth':'409484c8','split_depth':'409484c7',
        'normal_witness':{'x':1251,'y':133,'component':'nx','fused':'beb51c2a','split':'3f6c2739'},
    }


def build_post_split(head,dxc,*,primary_taps=False,packet_witness=False):
    import nw21_post_split_probe as post
    if primary_taps and packet_witness:
        raise ValueError('the uninstrumented packet lane cannot include tap shaders')

    out,run,timings,receipt,package,package_sha,_=begin_delivery(
        head,pre_height=True,output_name='cube-post-split-delivery')
    assets=ROOT/'build/cube-assets-2160p'
    start=time.monotonic()
    probes=post.prepare(assets,assets/'nw21_probe_variants.h',dxc,primary_taps=primary_taps)
    timings.append({'stage':'compile-post-split-deltas','seconds':round(time.monotonic()-start,3)})
    if probes['ordinary_package_sha256']!=package_sha or set(probes['cues'])!={'post-aa','post-ab'}:
        raise ValueError('post split receipt does not bind both cues and the ordinary UHD package')
    if packet_witness:
        import nw21_post_primary_taps as taps
        for key,cue in probes['cues'].items():
            for i,digest in taps.PINNED[key].items():
                if cue['variants'][f'{key}-split:{i}']['replacement']!=digest:
                    raise ValueError('the uninstrumented split DXIL differs from Diagnostics 11')
        probes['cues']['post-ab']['packet_witness']=ab_packet_witness()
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
        primary=cue['primary']['shader']
        expected={f'{key}-split':(primary,1)}
        if primary_taps:
            expected.update({f'{key}-fused-tap':(primary,),f'{key}-split-tap':(primary,1)})
            if key=='post-aa':
                expected.update({f'{key}-fused-arith':(primary,),f'{key}-split-arith':(1,)})
            if 'tap' not in cue:
                raise ValueError('missing witness-bound tap metadata')
        if set(cue['variants'])!={f'{mode}:{i}' for mode,ids in expected.items() for i in ids}:
            raise ValueError('post diagnostic swaps only the explicitly admitted shader slots')
        for mode,ids in expected.items():
            markers.append(f'NW21_DIAGNOSTIC_VARIANT={mode} baseline_package_sha256:{package_sha} modified_shaders:{len(ids)}')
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
    scope,guide=('post_ab_packet_diagnosis','nw21-post-ab-packet.md') if packet_witness else (
        ('post_primary_tap_diagnosis','nw21-post-primary-taps.md') if primary_taps else
        ('post_split_stage_diagnosis','nw21-post-split-profile.md'))
    receipt.update(scope=scope,post_probe=probes,previous_ordinary=post.PREVIOUS_ORDINARY,profiles={
        '2160p':{'production_nwp_sha256':package_sha,'probe_exe_sha256':sha(out/probe.name)}})
    publish_delivery(out,run,timings,receipt,guide)


def post_ab_row_warp_result(output):
    """Accept only the original/candidate uninstrumented native-UHD software comparison."""
    lines=output.splitlines()
    arms=[re.fullmatch(
        r'NW21_POST_PRIMARY_ARM=mode:(post-baseline|post-ab-row) tick:7273384 '
        r'vendor:1414 device:008c driver:([^ ]+) '
        r'fp32_image_sha256:([a-f0-9]{64}) fp32_normals_sha256:([a-f0-9]{64})',
        line,re.I) for line in lines if line.startswith('NW21_POST_PRIMARY_ARM=')]
    summary=[re.fullmatch(
        r'NW21_POST_AB_ROW_WARP=cue:c_post_ab tick:7273384 canvas:3840x2160 '
        r'strip:3840x128 ordinary_hits:(\d+) row_hits:(\d+) exact:1',line)
        for line in lines if line.startswith('NW21_POST_AB_ROW_WARP=')]
    if (len(arms)!=2 or not all(arms) or
            [a[1] for a in arms]!=['post-baseline','post-ab-row'] or
            arms[0].groups()[1:]!=arms[1].groups()[1:] or len(summary)!=1 or not summary[0]):
        raise ValueError('missing exact native AB row software parity')
    ordinary,row=map(int,summary[0].groups())
    if ordinary!=row or not 0<ordinary<=3840*128:
        raise ValueError('AB row software control was empty or did not bind the same hits')
    return dict(cue='c_post_ab',tick=7273384,scope='native-WARP-primary',
                strip=[3840,128],ordinary_hits=ordinary,row_hits=row,exact=True,
                driver=arms[0][2],image_sha256=arms[0][3],normals_sha256=arms[0][4])


def build_post_ab_row(head,dxc):
    import nw21_post_ab_row as row

    out,run,timings,receipt,package,package_sha,_=begin_delivery(
        head,pre_height=True,output_name='cube-post-ab-row-delivery')
    assets=ROOT/'build/cube-assets-2160p'
    start=time.monotonic()
    post=row.prepare(assets,assets/'nw21_probe_variants.h',dxc)
    timings.append({'stage':'compile-post-ab-row-delta','seconds':round(time.monotonic()-start,3)})
    if post['ordinary_package_sha256']!=package_sha or set(post['cues'])!={'post-ab'}:
        raise ValueError('AB row receipt does not bind the native UHD package')
    item=post['cues']['post-ab']
    key='post-ab-row:169'
    if (set(item['variants'])!={key} or item['primary']!={'instruction':636,'shader':169} or
            any(post[k]!=0 for k in ('additional_dispatches','additional_uav_barriers',
                                      'additional_working_buffer_bytes'))):
        raise ValueError('AB row must change only the fused shader, not its schedule or resources')
    target='nw_cube_probe_2160p'
    run('configure-post-ab-row','cmake','--preset','nw07-release','-DNW_ENFORCE_PINNED_TOOLCHAIN=ON',
        '-DNW_BUILD_AUDIO=ON',f'-DNW21_PROBE_2160P={assets.as_posix()}')
    run('link-post-ab-row','cmake','--build','--preset','nw07-release','--target',target,'--parallel','2')
    probe=ROOT/'build/nw07-release'/(target+'.exe')
    if cube_delivery.embedded_package(probe.read_bytes())!=package:
        raise ValueError('AB row probe did not embed the byte-exact ordinary package')
    linked=run('verify-post-ab-row-assets',probe,'--verify-probe-assets',capture=True)
    lines=linked.splitlines()
    delta=item['variants'][key]
    markers=[
        f'NW21_DIAGNOSTIC_VARIANT=post-baseline baseline_package_sha256:{package_sha} modified_shaders:0',
        f'NW21_DIAGNOSTIC_VARIANT=post-ab-row baseline_package_sha256:{package_sha} modified_shaders:1',
        f'NW21_SHADER_DELTA=id:169 from:{delta["ordinary"]} to:{delta["replacement"]}',
    ]
    if (sorted(line for line in lines if line.startswith(('NW21_DIAGNOSTIC_VARIANT=','NW21_SHADER_DELTA=')))
            !=sorted(markers) or lines.count('NW21_PROBE_ASSETS=verified hardware:not_run')!=1 or
            any(line.startswith('NW21_POST_STAGE_PLAN=') for line in lines)):
        raise ValueError('unexpected linked delta inventory')
    (out/'probe-assets.identity.txt').write_text(linked,encoding='utf-8')
    # Unlike observational split diagnostics, this candidate may not go to
    # hardware unless its uninstrumented exact software control qualifies.
    try:
        start=time.monotonic()
        result=subprocess.run([str(probe),'--probe-post-ab-row-warp'],cwd=ROOT,text=True,
                              stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=120)
    except subprocess.TimeoutExpired as timeout:
        print(timeout.stdout or '',flush=True)
        raise RuntimeError('AB row software control did not complete') from timeout
    timings.append({'stage':'warp-post-ab-row','seconds':round(time.monotonic()-start,3)})
    print(result.stdout,flush=True)
    result.check_returncode()
    post['warp']=post_ab_row_warp_result(result.stdout)
    print('NW21_POST_AB_ROW_WARP_RESULT='+json.dumps(post['warp'],separators=(',',':')),flush=True)
    shutil.copyfile(probe,out/probe.name)
    receipt.update(scope='post_ab_row',post_probe=post,profiles={
        '2160p':{'production_nwp_sha256':package_sha,'probe_exe_sha256':sha(out/probe.name)}})
    publish_delivery(out,run,timings,receipt,'nw21-post-ab-row.md')


def six_cue_warp_result(output,key,tick):
    import nw21_six_cue_probe as batch

    lines=output.splitlines()
    ops=[re.fullmatch(
        r'NW21_POST_PRIMARY_ARM=mode:([a-z-]+) tick:(\d+) vendor:1414 device:008c driver:([^ ]+) '
        r'fp32_image_sha256:([a-f0-9]{64}) fp32_normals_sha256:([a-f0-9]{64})',line)
        for line in lines if line.startswith('NW21_POST_PRIMARY_ARM=')]
    hit=[re.fullmatch(
        rf'NW21_SIX_WARP=cue:{key} tick:{tick} strip:3840x128 ordinary_hits:(\d+) candidate_hits:(\d+) exact:1',line)
        for line in lines if line.startswith('NW21_SIX_WARP=')]
    if (len(ops)!=2 or not all(ops) or [o[1] for o in ops]!=[batch.BASE,batch.mode(key)] or
            any(int(o[2])!=tick for o in ops) or ops[0].groups()[1:]!=ops[1].groups()[1:] or
            len(hit)!=1 or not hit[0] or any(l.startswith('NW21_SIX_WARP_DIFF=') for l in lines)):
        raise ValueError('missing exact paired native software primary receipt')
    baseline,candidate=map(int,hit[0].groups())
    if not 0<baseline==candidate<=3840*128:
        raise ValueError('empty or different native software hit coverage')
    return dict(scope='native-WARP-primary',exact=True,strip=[3840,128],tick=tick,
                ordinary_hits=baseline,candidate_hits=candidate,driver=ops[0][3],
                image_sha256=ops[0][4],normals_sha256=ops[0][5])


def build_six_cue(head,dxc):
    import nw21_six_cue_probe as batch

    out,run,timings,receipt,package,package_sha,_=begin_delivery(
        head,pre_height=True,output_name='cube-six-cue-delivery')
    assets=ROOT/'build/cube-assets-2160p'
    include=assets/'nw21_probe_variants.h'
    start=time.monotonic()
    ordinary,before,deltas=batch.prepare(assets,dxc)
    timings.append({'stage':'compile-six-cue-deltas','seconds':round(time.monotonic()-start,3)})
    if ordinary!=package_sha:
        raise ValueError('diagnostic baseline package differs from its ordinary build')
    probe=ROOT/'build/nw07-release/nw_cube_probe_2160p.exe'
    def link(suffix,candidates):
        batch.header(include,package_sha,candidates)
        run('configure-six-cue-'+suffix,'cmake','--preset','nw07-release','-DNW_ENFORCE_PINNED_TOOLCHAIN=ON',
            '-DNW_BUILD_AUDIO=ON',f'-DNW21_PROBE_2160P={assets.as_posix()}')
        run('link-six-cue-'+suffix,'cmake','--build','--preset','nw07-release','--target','nw_cube_probe_2160p','--parallel','2')
        if cube_delivery.embedded_package(probe.read_bytes())!=package:
            raise ValueError('six-cue probe did not embed the exact ordinary UHD package')

    link('local-candidates',deltas)
    ok={}
    refused={}
    for key in deltas:
        at=time.monotonic()
        try:
            result=subprocess.run([str(probe),'--probe-six-cue-warp',key],cwd=ROOT,text=True,
                stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=120)
        except subprocess.TimeoutExpired as timeout:
            print(timeout.stdout or '',flush=True)
            refused[key]='warp_timeout'
        else:
            print(result.stdout,flush=True)
            if result.returncode:
                refused[key]=f'warp_exit_{result.returncode}'
            else:
                try:
                    ok[key]=six_cue_warp_result(result.stdout,key,before[key]['tick'])
                except ValueError:
                    refused[key]='warp_unqualified_receipt'
        timings.append({'stage':'warp-six-cue-'+key,'seconds':round(time.monotonic()-at,3)})
        print('NW21_SIX_WARP_RESULT='+json.dumps(dict(cue=key,**(ok.get(key) or
              {'exact':False,'reason':refused[key]})),separators=(',',':')),flush=True)
    kept={key:delta for key,delta in deltas.items() if key in ok}
    if refused:
        # Exclude every rejected candidate from the executable rather than
        # simply telling the owner script not to select an embedded shader.
        link('qualified-only',kept)
    linked=run('verify-six-cue-assets',probe,'--verify-probe-assets',capture=True)
    found=linked.splitlines()
    markers=[f'NW21_DIAGNOSTIC_VARIANT={batch.BASE} baseline_package_sha256:{package_sha} modified_shaders:0']
    for delta in kept.values():
        markers.extend((f'NW21_DIAGNOSTIC_VARIANT={delta.mode} baseline_package_sha256:{package_sha} modified_shaders:1',
                        f'NW21_SHADER_DELTA=id:{delta.id} from:{delta.original} to:{batch.digest(delta.blob)}'))
    if (sorted(line for line in found if line.startswith(('NW21_DIAGNOSTIC_VARIANT=','NW21_SHADER_DELTA=')))!=sorted(markers)
            or found.count('NW21_PROBE_ASSETS=verified hardware:not_run')!=1):
        raise ValueError('linked six-cue variant inventory changed')
    (out/'probe-assets.identity.txt').write_text(linked,encoding='utf-8')
    shutil.copyfile(probe,out/probe.name)
    receipt.update(scope='six_cue_uhd',six_cue_probe=batch.receipt(package_sha,before,ok,refused,deltas),
        profiles={'2160p':{'production_nwp_sha256':package_sha,'probe_exe_sha256':sha(out/probe.name)}})
    publish_delivery(out,run,timings,receipt,'nw21-six-cue-uhd.md')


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


def post_tap_warp_result(output,cue):
    """Verify software tap/replay integrity, never an RTX diagnosis."""
    import nw21_post_primary_taps as tap

    lines=output.splitlines()
    def rows(prefix):
        return [row[len(prefix):] for row in lines if row.startswith(prefix)]
    gpu=rows('NW21_POST_TAP_ADAPTER=')
    if len(gpu)!=1 or not re.fullmatch(r'scope:warp vendor:1414 device:008C driver:[^ ]+',gpu[0]):
        raise ValueError('missing native WARP adapter receipt')
    results=rows('NW21_POST_TAP_RESULT=')
    result_rx=re.compile(rf'cue:{cue.key} tick:{cue.tick} scope:warp original_witness:software_control '
                         r'inputs:accepted arithmetic:(accepted|refused|not_applicable)')
    if len(results)!=1 or not (decision:=result_rx.fullmatch(results[0])):
        raise ValueError('input taps did not preserve the live WARP control')
    arith=decision[1]
    gates=rows('NW21_POST_TAP_GATE=')
    if (len(gates)!=2 or not re.fullmatch(r'tier:inputs status:accepted reason:[a-z_]+',gates[0]) or
            not re.fullmatch(rf'tier:arithmetic status:{arith} reason:[a-z_]+',gates[1]) or
            cue.key=='post-ab' and arith!='not_applicable'):
        raise ValueError('incorrect WARP gate sequence')
    bits='[a-f0-9]{8}'
    witness=rows('NW21_POST_TAP_WITNESS=')
    replay=rows('NW21_POST_TAP_REPLAY=')
    packets=rows('NW21_POST_TAP_PACKET=')
    records=rows('NW21_POST_TAP_RECORD=')
    sites=tap.WITNESSES[cue.key]
    record_n=3*len(sites)+(2 if arith=='accepted' else 0)
    if len(witness)!=len(sites) or len(packets)!=len(sites) or len(records)!=record_n:
        raise ValueError('missing exact software witness, packet, or qualified tap count')
    any_difference={}
    replay_pair=rf'fused:({bits}(?:,{bits}){{6}}) split:({bits}(?:,{bits}){{6}})'
    for j,(x,y,*_) in enumerate(sites):
        xy=f'x:{x} y:{y}'
        ow=re.fullmatch(rf'cue:{cue.key} tick:{cue.tick} {xy} {replay_pair}',witness[j])
        rt=[m for v in replay if (m:=re.fullmatch(rf'tier:inputs {xy} {replay_pair}',v))]
        if not ow or len(rt)!=1 or ow.groups()!=rt[0].groups():
            raise ValueError('software tap observer changed the selected output words')
        stored=re.fullmatch(rf'{xy} words:({bits}(?:,{bits}){{7}})',packets[j])
        if not stored:
            raise ValueError('missing pinned producer packet at selected coordinate')
        stored_words=stored[1].split(',')
        role_fields=[]
        for role_i,role in enumerate(tap.ROLES):
            found=re.fullmatch(rf'tier:inputs {xy} role:{role} words:({bits}(?:,{bits}){{95}})',
                               records[j*3+role_i])
            if not found:
                raise ValueError('missing raw tap role')
            words=found[1].split(',')
            if [int(v,16) for v in words[:8]]!=[tap.MAGIC,1,role_i,j,x,y,1,0]:
                raise ValueError('wrong raw tap ABI, hit flag, or coordinate')
            role_fields.append(words)
        if arith=='accepted':
            ar=[m for v in replay if (m:=re.fullmatch(rf'tier:arithmetic {xy} {replay_pair}',v))]
            if len(ar)!=1 or ar[0].groups()!=ow.groups():
                raise ValueError('accepted software arithmetic did not preserve the selected output')
            for k,role_i in enumerate((0,2)):
                role=tap.ROLES[role_i]
                found=re.fullmatch(rf'tier:arithmetic {xy} role:{role} words:({bits}(?:,{bits}){{95}})',
                                   records[3+k])
                if not found:
                    raise ValueError('missing accepted software arithmetic role')
                values=found[1].split(',')
                if ([int(v,16) for v in values[:8]]!=[tap.MAGIC,1,role_i,j,x,y,1,1] or
                    values[tap.FIELDS.index('final_r')]!=ow.groups()[k].split(',')[0]):
                    raise ValueError('arithmetic record is not bound to actual output')
        def packet(words):
            return words[14:17]+[words[11]]+words[17:20]+[words[10]]
        any_difference[f'{x},{y}']={
            'fused_vs_split_output':ow[1]!=ow[2],
            'pre_store_vs_stored':packet(role_fields[1])!=stored_words,
            'stored_vs_consumer':stored_words!=packet(role_fields[2]),
        }
    return dict(cue=cue.key,tick=cue.tick,scope='native-WARP-sparse-only',rows=136,
                inputs='accepted',arithmetic=arith,witnesses=any_difference)


def run_post_tap_warp(head):
    """Observe both exact-selected strips after the single updated ZIP is sealed."""
    import nw21_post_split_probe as post
    out=ROOT/'build/cube-post-split-delivery'
    receipt=json.loads((out/'build-receipt.json').read_bytes())
    probe=out/'nw_cube_probe_2160p.exe'
    if (not re.fullmatch('[a-f0-9]{40}',head) or receipt.get('pr_head')!=head or
            receipt.get('checkout')!=git('rev-parse','HEAD') or
            receipt.get('tree')!=git('rev-parse','HEAD^{tree}') or
            receipt.get('scope')!='post_primary_tap_diagnosis' or
            receipt.get('previous_ordinary')!=post.PREVIOUS_ORDINARY or
            sha(probe)!=receipt['profiles']['2160p']['probe_exe_sha256']):
        raise ValueError('not the sealed targeted primary diagnostic')
    for cue in post.CUES:
        try:
            observation=subprocess.run([str(probe),'--probe-post-primary-taps',cue.key,'--warp'],
                cwd=ROOT,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=120)
        except subprocess.TimeoutExpired as timeout:
            print(timeout.stdout or '',flush=True)
            raise RuntimeError(f'{cue.key} targeted WARP witness did not complete') from timeout
        print(observation.stdout,flush=True)
        observation.check_returncode()
        report=post_tap_warp_result(observation.stdout,cue)
        print('NW21_POST_TAP_WARP_RESULT='+json.dumps(report,separators=(',',':')),flush=True)


def post_ab_packet_warp_result(output):
    """Observe native software packet data; never substitute for the RTX witness."""
    lines=output.splitlines()
    def rows(prefix):
        return [line[len(prefix):] for line in lines if line.startswith(prefix)]
    gpu=rows('NW21_POST_PACKET_ADAPTER=')
    if len(gpu)!=1 or not re.fullmatch(r'scope:warp vendor:1414 device:008C driver:[^ ]+',gpu[0]):
        raise ValueError('missing native WARP packet adapter receipt')
    if rows('NW21_POST_PACKET_RESULT=')!=[
        'cue:post-ab tick:7273384 scope:warp original_witness:software_control status:accepted reason:qualified',
    ]:
        raise ValueError('original uninstrumented WARP packet control was refused')
    w=rows('NW21_POST_PACKET_WITNESS=')
    b=rows('NW21_POST_PACKET_BOUNDARY=')
    d=rows('NW21_POST_PACKET_DEPTH=')
    if len(w)!=2 or len(b)!=1 or len(d)!=1:
        raise ValueError('missing AB packet/control rows')
    raw7=r'([a-f0-9]{8}(?:,[a-f0-9]{8}){6})'
    raw8=r'([a-f0-9]{8}(?:,[a-f0-9]{8}){7})'
    control=[]
    for row,(x,y) in zip(w,((1251,133),(8,2)),strict=True):
        m=re.fullmatch(rf'x:{x} y:{y} fused:{raw7} split_before:{raw7} split_after:{raw7}',row)
        if not m or m[2]!=m[3]:
            raise ValueError('split replay did not preserve the two actual control sites')
        control.append(m.groups())
    packet=re.fullmatch(rf'x:8 y:2 first:{raw8} second:{raw8}',b[0])
    depth=re.fullmatch(r'x:8 y:2 before:([a-f0-9]{8}) repeat:([a-f0-9]{8})',d[0])
    if not packet or packet[1]!=packet[2] or not depth or depth[1]!=depth[2] or packet[1].split(',')[3]!=depth[1]:
        raise ValueError('producer-only depth is not bound to two identical packets')
    fused,split,_=control[1]
    return dict(cue='post-ab',scope='native-WARP-uninstrumented',tick=7273384,pixel=[8,2],
                fused=fused.split(',')[3],split=split.split(',')[3],stored=depth[1],
                stored_matches_split=split.split(',')[3]==depth[1],
                fused_matches_split_at_depth=fused.split(',')[3]==split.split(',')[3])


def run_post_ab_packet_warp(head):
    import nw21_post_split_probe as post
    out=ROOT/'build/cube-post-split-delivery'
    receipt=json.loads((out/'build-receipt.json').read_bytes())
    probe=out/'nw_cube_probe_2160p.exe'
    if (not re.fullmatch('[a-f0-9]{40}',head) or receipt.get('pr_head')!=head or
            receipt.get('checkout')!=git('rev-parse','HEAD') or
            receipt.get('tree')!=git('rev-parse','HEAD^{tree}') or
            receipt.get('scope')!='post_ab_packet_diagnosis' or
            receipt.get('previous_ordinary')!=post.PREVIOUS_ORDINARY or
            receipt['post_probe']['cues']['post-ab'].get('packet_witness')!=ab_packet_witness() or
            sha(probe)!=receipt['profiles']['2160p']['probe_exe_sha256']):
        raise ValueError('not the sealed uninstrumented packet witness')
    try:
        observation=subprocess.run([str(probe),'--probe-post-ab-packet','--warp'],
            cwd=ROOT,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=90)
    except subprocess.TimeoutExpired as timeout:
        print(timeout.stdout or '',flush=True)
        raise RuntimeError('AB software producer readback did not complete') from timeout
    print(observation.stdout,flush=True)
    observation.check_returncode()
    print('NW21_POST_PACKET_WARP_RESULT='+json.dumps(post_ab_packet_warp_result(observation.stdout),
                                                      separators=(',',':')),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--head',required=True)
    p.add_argument('--dxc',help='Opt in to the historical probe using exact pre-promotion assets')
    mode=p.add_mutually_exclusive_group()
    mode.add_argument('--post-split',action='store_true',help='Stage the two-cue diagnostic only')
    mode.add_argument('--post-primary-warp',action='store_true',help='Run a one-point software witness')
    mode.add_argument('--post-taps',action='store_true',help='Stage the targeted grouped primary diagnostic')
    mode.add_argument('--post-tap-warp',action='store_true',help='Run the sealed sparse diagnostic on WARP')
    mode.add_argument('--post-ab-packet',action='store_true',help='Stage only the uninstrumented AB packet diagnostic')
    mode.add_argument('--post-ab-packet-warp',action='store_true',help='Run the sealed AB packet control on WARP')
    mode.add_argument('--post-ab-row',action='store_true',help='Validate WARP parity and stage the AB fused row candidate')
    mode.add_argument('--six-cue',action='store_true',help='Batch qualified candidates and targeted ordinary six-cue profiles')
    a=p.parse_args()
    if a.post_primary_warp:
        if a.dxc is not None: p.error('--post-primary-warp uses the already sealed player')
        run_post_primary_warp(a.head)
    elif a.post_tap_warp:
        if a.dxc is not None: p.error('--post-tap-warp uses the already sealed player')
        run_post_tap_warp(a.head)
    elif a.post_ab_packet_warp:
        if a.dxc is not None: p.error('--post-ab-packet-warp uses the already sealed player')
        run_post_ab_packet_warp(a.head)
    elif a.six_cue:
        if not a.dxc: p.error('--six-cue requires the pinned DXC')
        build_six_cue(a.head,a.dxc)
    elif a.post_ab_row:
        if not a.dxc: p.error('--post-ab-row requires the pinned DXC')
        build_post_ab_row(a.head,a.dxc)
    elif a.post_split or a.post_taps or a.post_ab_packet:
        if a.dxc is None:
            p.error('the post split or tap build requires pinned --dxc')
        build_post_split(a.head,a.dxc,primary_taps=a.post_taps,packet_witness=a.post_ab_packet)
    elif a.dxc is None:
        build_playback(a.head)
    else:
        build_probe(a.head,a.dxc)
