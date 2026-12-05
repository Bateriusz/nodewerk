"""Portable guardrails for optional, fixed-input, non-shipping measurements."""
from dataclasses import dataclass, replace
from itertools import product
from pathlib import Path
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
import nw21_primary_diagnostic as probe


def test_replica_reorder_retains_tie_ids_grazing_and_all_original_events():
    source=(ROOT/'shaders/nw13/film_partition.hlsl').read_text()
    tagged=source+'\nbool traceObject('
    near=probe.variant_source(tagged,'near-first')
    assert near[:near.index('bool tracePartition(')]==tagged[:tagged.index('bool tracePartition(')]
    assert near[near.index('float3 o=localOrigin'):]==tagged[tagged.index('float3 o=localOrigin'):]
    assert 'replica=cell.y+partitionRepeats.y*(cell.x+partitionRepeats.x*cell.z);' in near
    # Noncubic dimensions detect transposed axes; +/-0 are grazing and do
    # not flip. Tied covered boundary hits must retain the original replica ID.
    dims=(3,2,4);rx,ry,rz=dims
    for direction in product((1.,-1.,0.,-0.),repeat=3):
        ordered=[]
        for i in range(rx*ry*rz):
            a=((i//ry)%rx,i%ry,i//(rx*ry))
            x,y,z=(n-1-c if d<0 else c for c,n,d in zip(a,dims,direction,strict=True))
            ordered.append(y+ry*(x+rx*z))
        assert sorted(ordered)==list(range(rx*ry*rz))
        events=[[(2 if n in (1,3,7) else 4,n,k) for k in (0,1)] for n in ordered]
        assert min(e for tile in events for e in tile)==(2,1,0)


def test_trace_witness_removes_only_direct_color_and_keeps_surface_inputs():
    src='uint sliceTint;\n'+probe.SHADE+'\nwriteDepth(hit.distance); writeNormal(hit.normal);'
    new=probe.variant_source(src,'trace-witness')
    assert probe.SHADE not in new and 'hit.position' in new and 'hit.localHit' in new
    assert 'hit.objectId' in new and 'hit.sliceTint' in new and new.endswith('writeNormal(hit.normal);')
    with pytest.raises(ValueError): probe.variant_source(src+src,'trace-witness')
    with pytest.raises(ValueError): probe.variant_source(src,'unsupported')


def test_deltas_bound_to_original_shader_id_and_immutable_package_fields(tmp_path):
    @dataclass(frozen=True)
    class Shader: shader_id:int;blob:bytes;entry_point:str='fixed'
    @dataclass(frozen=True)
    class Cap: compiler_fingerprint:str='x';profile_fingerprint:str='y';features:int=4
    @dataclass(frozen=True)
    class Package: shaders:tuple;capability:Cap;resources:tuple
    base=Package((Shader(83,b'old'),Shader(84,b'keep')),Cap(),('original',))
    candidate=replace(base,shaders=(Shader(83,b'new'),base.shaders[1]))
    delta=probe.ao_delta(base,candidate,'orientation')
    [change]=delta
    assert change.id==83 and change.original==probe.digest(b'old')
    header=tmp_path/'nw21_probe_variants.h'
    probe.write_header(header,'a'*64,('baseline','ao-orientation'),delta)
    h=header.read_text()
    assert probe.digest(b'new') in h and probe.digest(b'old') in h and 'a'*64 in h
    for bad in (replace(candidate,resources=('modified',)),
                replace(candidate,capability=replace(base.capability,features=0)),
                replace(candidate,shaders=(Shader(84,b'new'),base.shaders[1])),
                replace(candidate,shaders=(Shader(83,b'new','other'),base.shaders[1])),
                replace(candidate,shaders=())):
        with pytest.raises(ValueError): probe.ao_delta(base,bad,'orientation')


def test_unique_pr_guard_never_profiles_in_ci_or_changes_production_seal():
    yaml=(ROOT/'.github/workflows/ci.yml').read_text()
    a=yaml.index('    # Separate temporary physical-probe delivery;')
    b=yaml.index('    - name: Seal native-common payload',a)
    # Select the named historic producer and its adjacent scoped upload;
    # other projects' later comparison steps are not NW-21 guards.
    steps=yaml[a:b].split("\n    - ")
    title="name: Stage NW-21 ordinary UHD playback capture from the sealed player"
    [i]=[i for i,step in enumerate(steps) if step.splitlines()[0]==title]
    stage,upload=steps[i:i+2]
    guards=[]
    for step in (stage,upload):
        [guard]=[line for line in step.splitlines() if line.startswith("      if:")]
        guards.append(guard)
    assert guards[0]==guards[1]
    assert all(term in guards[0] for term in ("github.event_name == 'pull_request'","number == 70",
        "github.repository == 'Bateriusz/nodewerk'","head.repo.full_name == github.repository",
        "github.head_ref == 'nw21/native-cube-resolution-profiles'","cube_target.profiles[0] == '1080p'"))
    assert yaml.index('    - name: Seal 2160p Cube payload')<a
    assert 'python tools/ci/nw21_probe_delivery.py --head $env:NW21_PROBE_PR_HEAD' in stage
    assert '--dxc' not in stage+upload
    assert upload.splitlines()[0]=="uses: actions/upload-artifact@v4"
    assert "        name: the-cube-nw21-diagnostics-${{ github.event.pull_request.head.sha }}" in upload.splitlines()
    assert "        path: build/cube-probe-delivery/" in upload.splitlines()
    impl=(ROOT/'tools/ci/nw21_probe_delivery.py').read_text()
    assert '--verify-assets' in impl and '--verify-probe-assets' in impl and 'powershell.exe' in impl
    assert '--profile-native-variant' not in impl and '--play-cadence-variant' not in impl
    assert 'git(\'rev-parse\',head+\'^{tree}\')!=tree' in impl


def test_owner_probe_checks_numeric_native_exit_and_drains_both_streams():
    script=(ROOT/'tools/run-nw21-probes.ps1').read_text()
    assert 'Start-Process -FilePath' not in script
    assert '[Diagnostics.Process]::new()' in script and 'UseShellExecute=$false' in script
    assert script.count('.BaseStream.CopyToAsync(')==2
    assert 'Process.WaitForExit($TimeoutMs)' in script and '$code -isnot [int]' in script
    assert 'Complete-NW21ProbeChild $cube' in script and 'Complete-NW21ProbeChild $pm' in script
    assert 'Get-NW21Sha256 $PSCommandPath' in script and 'probe_exe_sha256' in script
    assert 'SHA256]::Create()' in script and '.ComputeHash($file)' in script
    builder=(ROOT/'tools/ci/nw21_probe_delivery.py').read_text()
    assert builder.index("'winps-5.1-child-regression'") < builder.index("shutil.copyfile(ROOT/'tools'/script")
    assert "'-File','tests/nw21_probe_process_smoke.ps1'" in builder

def test_shipping_uhd_changes_only_the_measured_primary_sources():
    import nw03_compiler as c
    import nw20_composition as composition
    import nw20_whole_film as whole
    import nw21_break_cache as cache
    film=composition.read(c.load_graph(ROOT/composition.GRAPH))
    visits=[(5,71),(6,92),(8,127),(9,148),(10,169)]
    for ordinal,sid in visits:
        for h in ('1080p','1440p','2160p'):
            extent=whole.RENDER_PROFILES[h]
            clip=film.clips[ordinal]
            def lower(order,cache=True,item=clip):
                return whole.scene_program(item,ordinal,16+ordinal,sid,extent,near_first=order,height_cache=cache)
            before,after=lower(False,False),lower(True)
            assert before[:2]==after[:2] and before[3]==after[3]
            changed = [i for i,(a,b) in enumerate(zip(before[2],after[2],strict=True)) if a!=b]
            if h=='2160p' and ordinal==8:
                assert changed==[0,1]
                for i in changed:
                    assert replace(before[2][i],hlsl=cache.candidate_hlsl(before[2][i].hlsl))==after[2][i]
                assert lower(True,item=replace(clip,sources={**clip.sources,'production':'0'*64}))==before
            elif h=='2160p':
                assert changed==[0]
                original=before[2][0]
                assert replace(original,hlsl=probe.variant_source(original.hlsl,'near-first'))==after[2][0]
            else:
                assert changed==[]


def test_focus_delivery_uses_shipping_uhd_only(tmp_path,monkeypatch):
    builder=(ROOT/'tools/ci/nw21_probe_delivery.py').read_text()
    script=(ROOT/'tools/run-nw21-probes.ps1').read_text()
    player=(ROOT/'src/cube/main.cpp').read_text()
    assert "'scope':'pre_height_ab'" in builder and "nw21_shipping_identity.verify(" in builder
    assert 'cube_delivery.embedded_package(exe.read_bytes())!=package' in builder
    assert 'cube-delivery-2160p' in builder and 'nw_cube_player_2160p.exe' in builder
    assert 'nw21_break_cache.prepare(' not in builder and 'height.prepare(assets' in builder
    ordinary=builder[builder.index('def build_playback('):builder.index('def build_probe(')]
    assert "begin_delivery(head,pre_height=True)" in ordinary
    assert "scope='ordinary_uhd_playback'" in ordinary
    assert 'shutil.copyfile(exe,delivered)' in ordinary
    assert 'cmake' not in ordinary and 'height.prepare' not in ordinary
    assert script.index("'--playback-cadence'") < script.index("'parity-break-baseline'")
    assert 'kHeight==2160u && argc==2 && std::strcmp(argv[1],"--playback-cadence")==0' in player
    assert 'play(player, window, media, shippingCadence)' in player
    assert "4'917'546u,5'513'701u" in player

    import json
    monkeypatch.syspath_prepend(str(ROOT/'tools/ci'))
    import nw21_probe_delivery as delivery
    package=b'verified package bytes'
    image=b'same ordinary executable bytes'
    sealed=tmp_path/'cube-delivery-2160p'
    source=tmp_path/'nw07-release'
    sealed.mkdir()
    source.mkdir()
    player=sealed/'the-cube-2160p.exe'
    player.write_bytes(image)
    (source/'nw_cube_player_2160p.exe').write_bytes(image)
    (sealed/'cube-build.json').write_text(json.dumps(dict(render_profile='2160p',render_extent=[3840,2160],
        package_sha256=probe.digest(package),executable_sha256=probe.digest(image))))
    monkeypatch.setattr(delivery.cube_delivery,'embedded_package',lambda _: package)
    assert delivery.sealed_uhd_player(tmp_path,package)==player
    player.write_bytes(b'not the sealed executable')
    with pytest.raises(ValueError,match='sealed UHD player'):
        delivery.sealed_uhd_player(tmp_path,package)


def test_break_cache_reuses_lifetime_and_keeps_real_hit_algorithm():
    from types import SimpleNamespace
    import nw21_break_cache as cache
    _,_,data,scratch,shaders,frame=cache.program()
    src=shaders[0].hlsl
    modified=cache.candidate_hlsl(src)
    a=src[src.index(cache.ANCHOR):src.index('bool traceObject(',src.index(cache.ANCHOR))]
    b=modified[modified.index(cache.ANCHOR):modified.index('bool traceObject(',modified.index(cache.ANCHOR))]
    assert b==a.replace(cache.TIME_BASIS,'    const uint cache=heightCacheBase();').replace(cache.GAIN,'').replace(cache.FOUR,cache.LOOKUP)
    assert 'heightAt(cell,basis,positive,time*0.25)' in modified and 'heightAt(cell,basis,negative,time*0.25)' in modified
    assert 'prepareHeightCache(lane,action);' in modified
    assert 'precise float2 heights=' in modified and 'asuint(heights)' in modified
    assert 'precise float2 heights=' not in cache.candidate_hlsl(src,precise=False)
    assert 'precise float2 expected=' in cache.witness_hlsl(src)
    p=SimpleNamespace(frame=[None]*474+list(frame),resources=[SimpleNamespace(resource_id=7,size_bytes=scratch)],
         parameters=[SimpleNamespace(name=name,value=value) for name,value in (
           ('nw.buffer.init.24',data),('nw05.present.width',(3840).to_bytes(4,'little')),
           ('nw05.present.height',(2160).to_bytes(4,'little')))])
    assert cache.check_schedule(p,data,scratch,frame)==99_533_488
    assert cache.HEIGHT_BYTES==33_800
    # An altered slot/barrier must not silently become a candidate.
    p.frame[485]=p.frame[487]
    with pytest.raises(ValueError,match='ordinary cue program changed'):
        cache.check_schedule(p,data,scratch,frame)
    p.frame[485]=frame[485-474]
    p.resources[0].size_bytes=scratch-1
    with pytest.raises(ValueError,match='dead-before-AO'):
        cache.check_schedule(p,data,scratch,frame)

def test_break_stage_probe_is_headless_and_runs_only_on_parity_failure_or_ci_software():
    p=(ROOT/'src/player/package_player.cpp').read_text()
    h=(ROOT/'src/player/package_player.h').read_text()
    cube=(ROOT/'src/cube/main.cpp').read_text()
    script=(ROOT/'tools/run-nw21-probes.ps1').read_text()
    build=(ROOT/'tools/ci/nw21_probe_delivery.py').read_text()
    assert "diagnostic_dispatch_cutoff = UINT32_MAX" in h
    assert 'config_.headless && op.instruction_index>config_.diagnostic_dispatch_cutoff' in p
    assert 'length > readback_bytes - offset' in p
    assert 'std::uint32_t cutoff=486u' in cube and 'config.diagnostic_dispatch_cutoff=cutoff' in cube
    assert 'readbackDiagnosticBuffer(7u,688u,count*12u,&normals)' in cube
    assert "try { Add-BreakParity $baseline $candidate } catch" in script
    assert script.index('Add-BreakFailureWitness\n            throw') < script.index("foreach($mode in @('break-baseline'")
    assert "'4917546','--warp'" not in build and 'nw_cube_probe_2160p' in build



def test_pre_height_each_cue_preserves_own_mapping_gains_and_schedule():
    from types import SimpleNamespace
    import nw21_pre_height_probe as height
    film=height.composition.read(height.compiler.load_graph(ROOT/height.composition.GRAPH))
    for q in height.CUES:
        raw,scratch,shaders,frame=height.program(film,q)
        clip=film.clips[q.ordinal]
        whole=height.whole
        args=(q.ordinal,q.ordinal+16,q.primary)
        shipping=whole.scene_program(clip,*args,height.known.EXTENT)
        assert (shipping[0],shipping[1],shipping[3])==(raw,scratch,frame)
        assert shipping[2][:2]==[replace(s,hlsl=height.candidate(s.hlsl,q)) for s in shaders[:2]]
        assert shipping[2][2:]==shaders[2:]
        for profile in ('1080p','1440p'):
            extent=whole.RENDER_PROFILES[profile]
            assert whole.scene_program(clip,*args,extent)==whole.scene_program(
                clip,*args,extent,pre_height_cache=False)
        for content in ('production','scene','geometry'):
            modified_clip=replace(clip,sources={**clip.sources,content:'0'*64})
            assert whole.scene_program(modified_clip,*args,height.known.EXTENT)==(raw,scratch,shaders,frame)
        src=shaders[0].hlsl
        modified=height.candidate(src,q)
        assert height.signed(q,1) in modified and height.signed(q,-1) in modified
        assert 'precise float2 heights=' in modified and 'precise float2 want=' in height.witness(src,q)
        assert ('precise float4 basis=' in modified)==(q.key=='pre-f')
        start=src.index(height.known.ANCHOR)
        end=src.index('bool traceObject(',start)
        updated=modified[modified.index(height.known.ANCHOR):]
        actual=updated[:updated.index('bool traceObject(')]
        assert actual==src[start:end].replace(height.known.TIME_BASIS,'    const uint cache=heightCacheBase();').replace(
            f'        float gain={q.gain};\n','').replace(height.FOUR,height.known.LOOKUP)
        table={f'nw.buffer.init.{16+q.ordinal}':raw,
            'nw05.present.width':(3840).to_bytes(4,'little'),'nw05.present.height':(2160).to_bytes(4,'little')}
        package=SimpleNamespace(frame=[None]*q.program_begin+frame,
            parameters=[SimpleNamespace(name=k,value=v) for k,v in table.items()],
            resources=[SimpleNamespace(resource_id=7,size_bytes=scratch)])
        begin=q.stride+12*3840*2160
        assert height.check_schedule(package,q,raw,scratch,frame)==[begin,begin+33_800]
        package.frame[q.program_begin+9]=package.frame[q.program_begin+8]
        with pytest.raises(ValueError,match='ordinary cue program changed'):
            height.check_schedule(package,q,raw,scratch,frame)
    assert height.CUES[0].gain!=height.CUES[1].gain


def test_pre_height_bundle_uses_baseline_first_and_gates_candidate_on_same_frame_hashes():
    script=(ROOT/'tools/run-nw21-probes.ps1').read_text()
    block=script[script.index('function Invoke-PreHeight {'):script.index('function Add-BreakTimings')]
    assert block.index("'--profile-pre-height',$key,$baseline")<block.index('if(-not $useCache)')<block.index("'--verify-pre-height-parity',$key,$candidate")
    assert block.index('if(-not (Add-PreHeightParity')<block.index("'B1-cache','B2-cache','A2-ordinary'")
    assert 'pre_height_cache_not_timed' in block
    source=(ROOT/'src/cube/main.cpp').read_text()
    assert 'preCue->sequence(),"NW21_PRE_HEIGHT_HASH"' in source and 'preCue->cutoff,preCue->segment' in source
    assert "{2'400'906u,2'304'005u}" in source and "{4'090'983u,4'278'867u}" in source


def test_post_split_preserves_actual_near_first_and_shading_math_and_requires_safe_packet():
    import nw21_post_split_probe as post
    film=post.composition.read(post.compiler.load_graph(ROOT/post.composition.GRAPH))
    for cue in post.CUES:
        data,scratch,shaders,frame=post.program(film,cue)
        main=shaders[0].hlsl
        trace,shade=post.sources(main)
        assert trace.replace(post.TRACE_BODY,post.PRIMARY)==main
        assert shade.replace(post.SHADE_BODY,post.PRIMARY)==main
        assert 'color=direct(' not in post.TRACE_BODY and post.SHADE in post.SHADE_BODY
        assert post.TRACE in post.TRACE_BODY and post.TRACE not in post.SHADE_BODY
        assert 'preparedScene.Store(aoAddress(pixel.xy),packet)' in trace
        assert 'preparedScene.Load(aoAddress(pixel.xy))' in shade
        assert 'transported.w' in shade and 'hit.sliceTint=packet&1u' in shade
        assert len(data) and scratch>=368+16*post.PIXELS
        assert frame[12].operands[-1].value==cue.primary and frame[15].operands[-1].value==cue.primary+3
        assert cue.sequence==(cue.begin-1,cue.begin,cue.tick,cue.end-1,cue.end,cue.tick)
        with pytest.raises(ValueError,match='no-shadow'):
            post.sources(main.replace('#define SHADOWS 0\n','#define SHADOWS 1\n'))
        with pytest.raises(ValueError,match='untransported'):
            post.sources(main.replace('    if(tinted)base=SURFACE_TINT;',
                                      '    if(tinted)base=SURFACE_TINT+hit.localHit;'))


def test_post_primary_witness_compares_raw_independent_components(tmp_path):
    import os
    import shutil
    import subprocess
    cxx=shutil.which('c++') or shutil.which('clang++')
    if os.name=='nt' or not cxx:
        pytest.skip('portable compiler witness, not native WARP execution')
    source=tmp_path/'post-witness.cpp'
    source.write_text(r'''
#include "cube/post_split_words.h"
#include "cube/post_tap_runtime.h"
#include <array>
#include <cassert>
namespace w=cube::post_witness;
template<std::size_t N>
void put(std::array<std::uint8_t,N>& bytes,std::size_t word,std::uint32_t value) {
    for (auto i=0u;i<4u;++i) bytes[word*4u+i]=static_cast<std::uint8_t>(value>>(8u*i));
}
int main() {
    std::array<std::uint8_t,32> a{}, b{};
    std::array<std::uint8_t,24> n{}, m{};
    assert(!w::Compare({a,{}},{b,m}));
    put(n,0,0x3f800000); put(n,3,0x7fc00000); m=n;
    const auto identical=w::Compare({a,n},{b,m});
    assert(identical->exact() && identical->ordinary_hits==1 && identical->split_hits==1);
    assert(identical->channels[4].nonfinite==1 && identical->channels[0].first==w::no_pixel);
    put(a,0,0xbf800001); put(b,0,0xbf800000);
    put(a,7,0x3f800000); put(b,7,0x3f800004);
    put(m,1,0x80000000);
    const auto changed=w::Compare({a,n},{b,m});
    assert(!changed->exact());
    assert(changed->channels[0].differences==1 && changed->channels[0].first==0);
    assert(changed->channels[0].max_finite_ulp==1);
    assert(changed->channels[3].differences==1 && changed->channels[3].first==1);
    assert(changed->channels[3].original==0x3f800000 && changed->channels[3].split==0x3f800004);
    assert(changed->channels[3].max_finite_ulp==4);
    assert(changed->channels[5].differences==1 && changed->channels[5].max_finite_ulp==0);
    assert(w::aa.size()==20 && w::aa.back().instruction==622 && w::ab.size()==13 && w::ab.back().instruction==676);
    constexpr w::Range display{"display",0,0,1,1,{"r","g","b","a"},4,1};
    const std::array<std::uint8_t,4> da{1,20,3,255}, db{1,22,3,255};
    const auto d=w::CompareRange(display,da,db);
    assert(d && (*d)[1].differences==1 && (*d)[1].first==0 && (*d)[1].max_finite_ulp==2);
    assert((*d)[1].original==20 && (*d)[1].split==22 && !w::CompareRange(display,da,a));
    namespace t=cube::post_tap;
    t::Record record{t::kMagic,t::kVersion,0,0,14,0,1,0,0,0,0xffffffffu};
    assert(t::ValidRecord(record,0,t::kAA[0],t::Role::Fused,t::Tier::Inputs));
    record[6]=0;
    assert(!t::ValidRecord(record,0,t::kAA[0],t::Role::Fused,t::Tier::Inputs));
}
''',encoding='utf-8',newline='\n')
    binary=tmp_path/'post-witness'
    subprocess.run([cxx,'-std=c++20','-Wall','-Wextra','-Werror','-Wshadow','-I',str(ROOT/'src'),
                    str(source),'-o',str(binary)],check=True)
    subprocess.run([str(binary)],check=True)


def test_post_primary_warp_receipt_requires_bound_non_vacuous_exact_rows(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT/'tools'/'ci'))
    from nw21_probe_delivery import post_primary_warp_result
    from nw21_post_split_probe import CUES
    for cue in CUES:
        common=f'tick:{cue.tick} vendor:1414 device:008c driver:unknown'
        a=f'NW21_POST_PRIMARY_ARM=mode:post-baseline {common} fp32_image_sha256:{"a"*64} fp32_normals_sha256:{"b"*64}'
        b=f'NW21_POST_PRIMARY_ARM=mode:{cue.key}-split {common} fp32_image_sha256:{"a"*64} fp32_normals_sha256:{"b"*64}'
        rows=[f'NW21_POST_PRIMARY_COMPONENT=name:{x} differences:0 nonfinite:0 first_x:-1 first_y:-1 '
              'ordinary:00000000 split:00000000 max_finite_ulp:0'
              for x in ('r','g','b','depth','nx','ny','nz')]
        summary=(f'NW21_POST_PRIMARY_WITNESS=software:1 cue:{cue.key.replace("post-","c_post_")} tick:{cue.tick} '
                 'canvas:3840x2160 strip:3840x128 ordinary_hits:491520 split_hits:491520 exact:1')
        exact='\n'.join([a,b,*rows,summary])
        result=post_primary_warp_result(exact,cue)
        assert result['exact'] and result['tick']==cue.tick
        with pytest.raises(ValueError,match='vacuous'):
            post_primary_warp_result(exact.replace('ordinary_hits:491520','ordinary_hits:0'),cue)
        rows[0]=('NW21_POST_PRIMARY_COMPONENT=name:r differences:1 nonfinite:0 first_x:1 first_y:2 '
                 'ordinary:3f800000 split:3f800001 max_finite_ulp:1')
        b=b.replace('image_sha256:'+'a'*64,'image_sha256:'+'c'*64)
        diff='\n'.join([a,b,*rows,summary.replace('exact:1','exact:0')])
        result=post_primary_warp_result(diff,cue)
        assert not result['exact'] and result['components'][0]['x']==1
        with pytest.raises(ValueError,match='coordinate'):
            post_primary_warp_result(diff.replace('first_x:1','first_x:3840'),cue)
        with pytest.raises(ValueError,match='exact ordinary/split'):
            post_primary_warp_result(diff.replace('driver:unknown fp32_image_sha256:'+'c'*64,
                'driver:other fp32_image_sha256:'+'c'*64),cue)


def test_post_primary_taps_admit_only_exact_sources_slots_and_scratch():
    import nw21_post_primary_taps as tap
    import nw21_post_split_probe as post
    film=post.composition.read(post.compiler.load_graph(post.ROOT/post.composition.GRAPH))
    assert tap.FIELDS[11]=='depth' and tap.FIELDS[12]=='hit_distance' and tap.FIELDS[66]=='final_r'
    for cue in post.CUES:
        data,scratch,source,_=post.program(film,cue)
        original=source[0].hlsl
        variants=tap.variants(cue,original)
        assert set(variants)=={mode for mode in tap.MODES if mode.startswith(cue.key)}
        assert set(variants[cue.key+'-fused-tap'])=={cue.primary}
        assert set(variants[cue.key+'-split-tap'])=={cue.primary,1}
        for group in variants.values():
            for modified in group.values():
                assert 'postTapInput(' in modified and '132710768u+(sample*3u+role)*384u' in modified
                assert post.OUTPUT.split('(')[0] in modified and '#define FRAME_WIDTH 3840' in modified
                assert modified.index('if(all(pixel.xy==')>modified.index('void CSMain(')
        if cue.key=='post-aa':
            assert set(variants[cue.key+'-split-arith'])=={1}
            assert 'postTapPut(at,66u,asuint(result.r))' in variants[cue.key+'-split-arith'][1]
        meta=tap.inventory(cue,{'handoff_bytes':{'future_ao':[368+12*post.PIXELS,tap.BASE]}})
        assert len(data) and tap.BASE<meta['end']<=scratch
        assert [x['y'] for x in meta['witnesses']][-1]<136
        with pytest.raises(ValueError,match='overlap'):
            tap.inventory(cue,{'handoff_bytes':{'future_ao':[0,tap.BASE+4]}})
        with pytest.raises(ValueError):
            tap.variants(cue,original.replace(post.SHADE,'        color=miss(ray);\n'))


def test_post_tap_warp_receipt_refuses_observer_effect_and_reports_packet_difference(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT/'tools'/'ci'))
    from nw21_probe_delivery import post_tap_warp_result
    from nw21_post_split_probe import CUES
    import nw21_post_primary_taps as tap
    for cue in CUES:
        lines=['NW21_POST_TAP_ADAPTER=scope:warp vendor:1414 device:008C driver:fixture',
               'NW21_POST_TAP_GATE=tier:inputs status:accepted reason:qualified',
               'NW21_POST_TAP_GATE=tier:arithmetic status:not_applicable reason:not_needed']
        bits=lambda words: ','.join(f'{w:08x}' for w in words)
        output=bits([0x3f800001]+[0]*6)
        for j,(x,y,*_) in enumerate(tap.WITNESSES[cue.key]):
            common=f'x:{x} y:{y} fused:{output} split:{output}'
            lines.append(f'NW21_POST_TAP_WITNESS=cue:{cue.key} tick:{cue.tick} {common}')
            lines.append(f'NW21_POST_TAP_REPLAY=tier:inputs {common}')
            lines.append(f'NW21_POST_TAP_PACKET=x:{x} y:{y} words:'+bits([0]*8))
            for role_i,role in enumerate(tap.ROLES):
                words=[tap.MAGIC,1,role_i,j,x,y,1,0]+[0]*88
                lines.append(f'NW21_POST_TAP_RECORD=tier:inputs x:{x} y:{y} role:{role} words:'+bits(words))
        lines.append(f'NW21_POST_TAP_RESULT=cue:{cue.key} tick:{cue.tick} scope:warp '
                     'original_witness:software_control inputs:accepted arithmetic:not_applicable')
        raw='\n'.join(lines)
        result=post_tap_warp_result(raw,cue)
        assert result['rows']==136 and all(not any(x.values()) for x in result['witnesses'].values())
        mismatch=raw.replace(output,'3f800002'+output[8:],1)
        with pytest.raises(ValueError,match='observer'):
            post_tap_warp_result(mismatch,cue)
        changed=raw.replace(' words:'+bits([0]*8),' words:'+bits([1]+[0]*7),1)
        assert all(next(iter(post_tap_warp_result(changed,cue)['witnesses'].values()))[k]
                   for k in ('pre_store_vs_stored','stored_vs_consumer'))


def test_post_ab_uninstrumented_warp_packet_requires_two_stable_boundaries(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT/'tools'/'ci'))
    from nw21_probe_delivery import ab_packet_witness, post_ab_packet_warp_result
    witness=ab_packet_witness()
    assert (witness['resource'],witness['byte_offset'],witness['pixel'])==(2,123020,[8,2])
    assert witness['producer_shader']==169 and witness['split_depth']=='409484c7'
    bits=lambda n,at,word: ','.join(word if i==at else '00000000' for i in range(n))
    exact=bits(7,3,'409484c7')
    packet=bits(8,3,'409484c7')
    rows=[
        'NW21_POST_PACKET_ADAPTER=scope:warp vendor:1414 device:008C driver:fixture',
        *[f'NW21_POST_PACKET_WITNESS=x:{x} y:{y} fused:{exact} split_before:{exact} split_after:{exact}'
          for x,y in ((1251,133),(8,2))],
        f'NW21_POST_PACKET_BOUNDARY=x:8 y:2 first:{packet} second:{packet}',
        'NW21_POST_PACKET_DEPTH=x:8 y:2 before:409484c7 repeat:409484c7',
        'NW21_POST_PACKET_RESULT=cue:post-ab tick:7273384 scope:warp '
        'original_witness:software_control status:accepted reason:qualified',
    ]
    raw='\n'.join(rows)
    result=post_ab_packet_warp_result(raw)
    assert result['stored_matches_split'] and result['stored']==result['split']=='409484c7'
    changed='\n'.join(rows[:3]+[r.replace('409484c7','409484c8') for r in rows[3:5]]+rows[5:])
    assert not post_ab_packet_warp_result(changed)['stored_matches_split']
    with pytest.raises(ValueError,match='identical packets'):
        post_ab_packet_warp_result(raw.replace('repeat:409484c7','repeat:409484c8'))
    with pytest.raises(ValueError,match='split replay'):
        post_ab_packet_warp_result(raw.replace('split_after:'+exact,'split_after:'+bits(7,3,'409484c8'),1))
    with pytest.raises(ValueError,match='was refused'):
        post_ab_packet_warp_result(raw.replace('status:accepted','status:refused'))
