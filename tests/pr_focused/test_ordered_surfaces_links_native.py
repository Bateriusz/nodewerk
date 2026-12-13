"""Disposable negative/custody controls; synthetic programs are not GPU evidence."""
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import ast
import gzip
import json
from pathlib import Path
import struct
import sys
import subprocess
import threading
import time
from types import SimpleNamespace

import pytest

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'tools'),str(ROOT/'tools/ci'),str(ROOT/'tools/ci/pr_focused'),str(ROOT/'tests')]
import nw03_compiler as compiler
import ordered_surfaces_compile_memo as memo
import ordered_surfaces_links_native as proof
import ordered_surfaces_source_controls as controls
import runner_budget
from test_nw06_retained_wire import standalone


def donor_boundaries():
    # Execute the real donor/restoration expressions without running their
    # surrounding Windows build/capture orchestration. Do not copy their logic:
    # reverting either list to a tuple must fail this public-codec regression.
    tree=ast.parse(Path(proof.__file__).read_text(encoding='utf-8'))
    packages,=[node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name=='packages']
    changed,=[node.value for node in ast.walk(packages) if isinstance(node,ast.Assign)
              and any(isinstance(target,ast.Name) and target.id=='changed' for target in node.targets)]
    restore,=[node for node in ast.walk(tree) if isinstance(node,ast.Call)
              and isinstance(node.func,ast.Name) and node.func.id=='need' and len(node.args)==2
              and isinstance(node.args[1],ast.Constant)
              and node.args[1].value=='donor changed additional package fields']
    return tuple(compile(ast.Expression(node),proof.__file__,'eval') for node in (changed,restore))


@pytest.fixture(scope='module')
def donor_public_records():
    # Structurally valid public records; synthetic DXIL is only a wire control.
    # The author also replays these same expressions on the retained Windows
    # source package and actual wrong-endpoint DXIL outside this portable test.
    raw=proof.nwp.encode_package(standalone(document=controls.front_control()))
    baseline=proof.nwp.decode_package(raw,allow_dev=False)
    shader,=[row for row in baseline.shaders if row.shader_id==607]
    blob=bytearray(shader.blob);blob[-4:]=struct.pack('<I',1)
    assert bytes(blob)!=shader.blob
    return raw,baseline,bytes(blob),donor_boundaries()


def test_executable_donor_public_roundtrip_and_exact_restoration(donor_public_records):
    original,baseline,blob,(create,restore)=donor_public_records
    changed=eval(create,{**vars(proof),'model':baseline,'result':dict(blob=blob)})
    raw=proof.nwp.encode_package(changed)
    decoded=proof.nwp.decode_package(raw,allow_dev=False)
    assert type(changed.shaders) is list and decoded==changed
    assert raw!=original and proof.nwp.encode_package(decoded)==raw
    assert [s.shader_id for s,b in zip(decoded.shaders,baseline.shaders,strict=True) if s!=b]==[607]
    eval(restore,{**vars(proof),'model':decoded,'baseline':baseline})
    restored=replace(decoded,shaders=[replace(s,blob=b.blob) if s.shader_id==607 else s
                                     for s,b in zip(decoded.shaders,baseline.shaders,strict=True)])
    assert restored==baseline and proof.nwp.encode_package(restored)==original
    # Public model equality intentionally distinguishes unsupported container
    # representation even when its encoded package happens to be identical.
    wrong_type=replace(changed,shaders=tuple(changed.shaders))
    assert wrong_type!=decoded and proof.nwp.encode_package(wrong_type)==raw


@pytest.mark.parametrize('poison',['other-program','compiler-identity'])
def test_donor_restoration_rejects_additional_public_package_changes(donor_public_records,poison):
    _,baseline,blob,(create,restore)=donor_public_records
    changed=eval(create,{**vars(proof),'model':baseline,'result':dict(blob=blob)})
    if poison=='other-program':
        other=next(s.shader_id for s in changed.shaders if s.shader_id!=607 and s.target=='cs_6_0')
        changed=replace(changed,shaders=[replace(s,blob=blob) if s.shader_id==other else s for s in changed.shaders])
    else:
        capability=replace(changed.capability,compiler_fingerprint='sha256:v1:'+'f'*64)
        changed=replace(changed,capability=replace(capability,profile_fingerprint=capability.computed_profile_fingerprint()))
    decoded=proof.nwp.decode_package(proof.nwp.encode_package(changed),allow_dev=False)
    assert decoded==changed
    with pytest.raises(ValueError,match='donor changed additional package fields'):
        eval(restore,{**vars(proof),'model':decoded,'baseline':baseline})


@pytest.fixture
def program(tmp_path,monkeypatch):
    # The cache controls use an explicitly synthetic compile/validation boundary.
    # A separate author replay uses preserved actual Windows DXIL through the
    # unmodified public validator. No test fixture is native evidence.
    shader=proof.retained.lower_program(controls.front_control()).shaders[0].generated
    tools={name:dict(path=str(tmp_path/name),sha256=sha256(name.encode()).hexdigest())
           for name in ('dxc','dxcompiler.dll','dxil.dll')}
    identity=dict(source_sha='a'*40,run_id='synthetic-control')
    calls=[]
    def validator(blob,**kwargs):
        assert blob.startswith(b'synthetic-source:') and kwargs['allow_test_container'] is False
        return dict(shader_model=shader.target,is_test_container=False,sha256=sha256(blob).hexdigest())
    monkeypatch.setattr(compiler,'validate_dxil_container',validator)
    def compile(shader,path,**options):
        calls.append((shader,path,options));blob=b'synthetic-source:'+shader.hlsl.encode()
        Path(path).parent.mkdir(parents=True,exist_ok=True);Path(path).write_bytes(blob)
        Path(path).with_suffix('.hlsl').write_text(shader.hlsl)
        return dict(blob=blob,validation=validator(blob,allow_test_container=False),
            measured_dxc_version=memo.VERSION,dxc_executable=tools['dxc']['path'],hlsl_sha256=shader.hlsl_sha256,
            is_test_container=False,dxc_flags=['-T',shader.target,'-E',shader.entry_point,'-HV','2021','-O2',
                                              '-Qstrip_reflect','-Qstrip_debug'])
    return shader,tools,identity,compile,calls


def test_exact_seed_reuse_keeps_disjoint_mutable_owners_and_full_options(tmp_path,program):
    shader,tools,identity,compile,calls=program
    seed=tmp_path/'seed';writer=memo.Memo(seed,identity,tools,compile)
    a=writer(shader,tmp_path/'a.dxil',dxc_executable=tools['dxc']['path'])
    b=writer(shader,tmp_path/'b.dxil',dxc_executable=tools['dxc']['path'])
    assert a==b and len(calls)==1
    assert writer.receipt()['api_calls']==2 and writer.receipt()['hits']==1
    stamp=memo.seal(seed,identity,tools)
    assert len(memo.records(seed,identity,tools))==1
    for name in ('one','two'):
        cache=tmp_path/name;assert memo.clone(seed,cache,identity,tools)==stamp
        worker=memo.Memo(cache,identity,tools,compile)
        assert worker(shader,tmp_path/(name+'.dxil'),dxc_executable=tools['dxc']['path'])==a
        assert worker.receipt()['compiler_calls']==0 and worker.receipt()['seed_sha256']==stamp
        edited=replace(shader,hlsl=shader.hlsl+'\n// independent valid edit\n')
        worker(edited,tmp_path/(name+'-edit.dxil'),dxc_executable=tools['dxc']['path'])
        assert worker.receipt()['compiler_calls']==1
        assert memo.verify_seed(seed,identity,tools)==stamp
    assert len(calls)==3


def master_seed_receipts(tmp_path,program):
    shader,tools,identity,compile,calls=program
    other=replace(shader,hlsl=shader.hlsl+'\n// additional whole-master role\n')
    master_shaders=[shader,other]
    seed=tmp_path/'master-seed';writer=memo.Memo(seed,identity,tools,compile)
    master_results=[writer(item,tmp_path/('master-'+str(i)+'.dxil'),
                           dxc_executable=tools['dxc']['path']) for i,item in enumerate(master_shaders)]
    master_receipt=dict(status='complete',**writer.receipt())
    stamp=memo.seal(seed,identity,tools);records=memo.records(seed,identity,tools)
    private=tmp_path/'ordinary-direct';memo.clone(seed,private,identity,tools)
    direct=memo.Memo(private,identity,tools,compile)
    actual=direct(shader,tmp_path/'direct.dxil',dxc_executable=tools['dxc']['path'])
    direct_receipt=dict(status='complete',**direct.receipt())
    model=lambda results:SimpleNamespace(shaders=tuple(SimpleNamespace(blob=row['blob']) for row in results))
    assert len(calls)==2
    return dict(tools=tools,context=identity,seed_sha=stamp,seed_records=records,
        master=(proof.cases()['master-1080p'],model(master_results),master_shaders,master_receipt),
        direct=(proof.cases()['direct-1080p'],model([actual]),[shader],direct_receipt))


def test_receiver_binds_master_only_seed_and_distinct_direct_hits_before_master_iteration(tmp_path,program):
    values=master_seed_receipts(tmp_path,program);expected={}
    # Native/receiver chronology stays direct then master even though their
    # compile order changed. The direct role cannot manufacture seed custody.
    for role in ('direct','master'):
        case,model,generated,record=values[role]
        proof.check_reuse(record,case,model,generated,values['context'],values['tools'],
            values['seed_sha'],values['seed_records'],expected)
        if role=='direct':assert expected=={}
    assert set(expected)==set(values['seed_records'])
    assert values['direct'][3]['hits']==1 and values['direct'][3]['compiler_calls']==0
    assert values['master'][3]['hits']==0 and values['master'][3]['compiler_calls']==2


@pytest.mark.parametrize('poison',['master-inherits','master-hit','old-direct-cold','foreign-direct-seed',
                                  'direct-outside-master','substituted-master',
                                  'seed-hit-sha','seed-hit-bytes','seed-hit-binding'])
def test_receiver_rejects_old_seed_order_and_foreign_direct_custody(tmp_path,program,poison):
    values=master_seed_receipts(tmp_path,program)
    role='master' if poison.startswith('master-') else 'direct'
    case,model,generated,record=values[role];record=deepcopy(record)
    records=deepcopy(values['seed_records'])
    if poison=='master-inherits':record['seed_sha256']=values['seed_sha']
    elif poison=='master-hit':
        record['calls'][0]['mode']='hit';record['hits']+=1;record['compiler_calls']-=1
    elif poison=='old-direct-cold':
        record['seed_sha256']=None;record['hits']=0;record['compiler_calls']=1
        record['calls'][0]['mode']='compile'
    elif poison=='foreign-direct-seed':record['seed_sha256']='f'*64
    elif poison=='direct-outside-master':records.pop(memo.key_for(generated[0],values['tools']))
    elif poison=='substituted-master':record=deepcopy(values['master'][3])
    elif poison.startswith('seed-hit-'):
        hit=records[memo.key_for(generated[0],values['tools'])]
        if poison=='seed-hit-sha':hit['sha256']='f'*64
        elif poison=='seed-hit-bytes':hit['bytes']+=1
        else:hit['binding']['entry']='foreign_entry'
    with pytest.raises(ValueError):
        proof.check_reuse(record,case,model,generated,values['context'],values['tools'],
            values['seed_sha'],records,{})


@pytest.mark.parametrize('poison',['blob','length','metadata','extra','missing','identity','dll','after-clone'])
def test_closed_seed_rejects_poison_and_foreign_tool_identity(tmp_path,program,poison):
    shader,tools,identity,compile,_=program
    seed=tmp_path/'seed';writer=memo.Memo(seed,identity,tools,compile)
    writer(shader,tmp_path/'a.dxil',dxc_executable=tools['dxc']['path']);memo.seal(seed,identity,tools)
    blob=next(seed.glob('*.dxil'));meta=blob.with_suffix('.json')
    if poison=='blob':blob.write_bytes(b'changed'+blob.read_bytes()[7:])
    elif poison=='length':blob.write_bytes(blob.read_bytes()+b'\0')
    elif poison=='metadata':meta.write_bytes(meta.read_bytes().replace(b'O2',b'O3'))
    elif poison=='extra':(seed/'foreign.json').write_text('{}')
    elif poison=='missing':blob.unlink()
    elif poison=='identity':identity=dict(identity,source_sha='b'*40)
    elif poison=='dll':tools=deepcopy(tools);tools['dxil.dll']['sha256']='f'*64
    elif poison=='after-clone':
        worker=memo.Memo(seed,identity,tools,compile);blob.write_bytes(b'corrupt')
        with pytest.raises(ValueError):worker(shader,tmp_path/'b.dxil',dxc_executable=tools['dxc']['path'])
        return
    with pytest.raises(ValueError):memo.clone(seed,tmp_path/'new',identity,tools)


@pytest.mark.parametrize('option',[{'optimization':'Od'},{'allow_unpinned_dxc':True},{'allow_test_payloads':True},
                                  {'pinned_dxc_version':'foreign'},{'qualified_shader_model':'cs_6_5'}])
def test_compiler_api_entry_cannot_hide_rejected_options(tmp_path,program,option):
    shader,tools,identity,compile,calls=program
    worker=memo.Memo(tmp_path/'cache',identity,tools,compile)
    with pytest.raises(ValueError):worker(shader,tmp_path/'a.dxil',dxc_executable=tools['dxc']['path'],**option)
    assert not calls and worker.receipt()['api_calls']==1 and worker.receipt()['hits']==0


def test_failed_compile_does_not_create_a_reusable_program_pair(tmp_path,program):
    shader,tools,identity,_,_=program
    def fail(*args,**kwargs):raise RuntimeError('actual compiler stopped')
    writer=memo.Memo(tmp_path/'cache',identity,tools,fail)
    with pytest.raises(RuntimeError):writer(shader,tmp_path/'a.dxil',dxc_executable=tools['dxc']['path'])
    assert writer.receipt()['compiler_calls']==1 and writer.receipt()['api_calls']==1
    assert memo.inventory(tmp_path/'cache')==[]


def test_current_ordinary_convex_admission_precedes_a_memo_hit(tmp_path,program,monkeypatch):
    shader,tools,identity,compile,calls=program
    writer=memo.Memo(tmp_path/'cache',identity,tools,compile)
    writer(shader,tmp_path/'a.dxil',dxc_executable=tools['dxc']['path'])
    def rejected(selected,optimization):
        assert selected is shader and optimization=='O2'
        raise ValueError('ordinary current-main convex admission')
    monkeypatch.setattr(memo.film_convex_fields,'require_shader',rejected)
    with pytest.raises(ValueError,match='ordinary current-main convex admission'):
        writer(shader,tmp_path/'b.dxil',dxc_executable=tools['dxc']['path'])
    assert len(calls)==1 and writer.receipt()['hits']==0 and writer.receipt()['api_calls']==2


@pytest.mark.skipif(sys.platform!='win32',reason='actual private Job retirement is a Windows owner control')
def test_failed_owned_writer_retires_and_cannot_promote_seed(tmp_path):
    # Exercise the actual process-family owner. Even a retired failed writer
    # does not authorize promotion; neither mutable nor evidence copy appears.
    owner=runner_budget.OwnedBuilds(8,8,8,3)
    with pytest.raises(runner_budget.BoundedCommandFailure) as caught:
        owner.call('failed-seed-control',owner.family(),[sys.executable,'-c',
            'from pathlib import Path; Path("partial").write_bytes(b"not a seed"); raise SystemExit(7)'],
            cwd=tmp_path,env=proof.owned_environment(tmp_path,1),phase='build')
    result=caught.value.result
    assert result.safe_to_release and result.returncode==7
    with pytest.raises(ValueError,match='retired successfully'):
        proof.promote_seed(tmp_path,{}, {},result)
    assert not (tmp_path/'immutable-program-cache').exists() and not (tmp_path/'evidence/program-seed').exists()
    with pytest.raises(ValueError,match='retired successfully'):
        proof.promote_seed(tmp_path,{}, {},SimpleNamespace(status='succeeded',safe_to_release=False))


@pytest.mark.parametrize('status,safe',[('failed',True),('failed',False),('timed_out',True),('succeeded',False)])
def test_seed_promotion_requires_success_and_confirmed_retirement(tmp_path,status,safe):
    with pytest.raises(ValueError,match='retired successfully'):
        proof.promote_seed(tmp_path,{}, {},SimpleNamespace(status=status,safe_to_release=safe))
    assert not list(tmp_path.iterdir())


def test_direct_uhd_calls_no_compile_or_discovery_api(tmp_path):
    graph=controls.front_control();graph.settings.update(nw06_output_width='3840',nw06_output_height='2160')
    result=proof.direct_uhd_negative(graph,{'dxc':{'path':'never-launch.exe'}},tmp_path)
    assert result['bytes']==132710400
    assert all(result[key]==0 for key in ('resolve_calls','compiler_api_calls','version_calls','dxc_subprocess_calls'))


def test_lossless_frame_boundary_rejects_trailing_concatenated_and_excess_bytes(tmp_path):
    raw=struct.pack('<8f',0,0,0,1,.25,.5,1,1);path=tmp_path/'frame_000.rgba32f.gz'
    path.write_bytes(gzip.compress(raw,mtime=0));assert proof.frame_bytes(tmp_path,0,(2,1))==raw
    for bad in (gzip.compress(raw[:-1]),gzip.compress(raw+b'\0'),gzip.compress(raw)+b'x',
                gzip.compress(raw)+gzip.compress(raw),gzip.compress(raw)[:-4]):
        path.write_bytes(bad)
        with pytest.raises(ValueError):proof.frame_bytes(tmp_path,0,(2,1))


def test_fixed_inventory_and_ordinary_post_color_reference():
    cases=proof.cases()
    assert len(cases)==17 and sum(len(r['ticks']) for r in cases.values())==35
    assert cases['reentry']['ticks']==(0,1000,2000,0)
    raw=struct.pack('<4f',.25,.5,.75,1)
    assert proof.frame_difference(raw,raw)==dict(changed_pixels=0,maximum_difference=0.)
    assert proof.frame_reference_error(raw,struct.pack('<4f',1,1,1,1),1,title=True)==(0.,1.)
    assert proof.frame_reference_error(raw,struct.pack('<4f',0,.25,.5,1),.25)==(0.,.5)


def preparation_receipt():
    def row(start,elapsed,slots):
        return dict(start_seconds=start,elapsed_seconds=elapsed,slots=slots)
    return dict(cpu_slots=4,timing=dict(runtime=row(0,10,2),graphics=row(0,8,2),reader=row(10,5,1),
        **{'source-preparation':row(10,15,1)},packages=row(25,30,4),capture=row(55,5,1)),
        source_window=dict(start_seconds=10,cutoff_seconds=370,end_seconds=55,seconds_limit=360))


def compiler_owners(receipt):
    context=dict(source_sha='a'*40,run_id='synthetic-ownership-control')
    names=['seed',*proof.post_seed_cases()]
    commands=[]
    for i,name in enumerate(names):
        start,end,slots=(25,35,4) if i==0 else (35+2*((i-1)//4),37+2*((i-1)//4),1)
        commands.append(dict(case=name,slots=slots,safe_to_release=True,status='succeeded',returncode=0,
            start_remaining_seconds=370-start,end_remaining_seconds=370-end))
    return context,dict(identity=context,commands=commands)


def test_phase_receipt_keeps_original_deadline_nested_budget_and_retired_compiler_children():
    receipt=preparation_receipt();proof.check_preparation(receipt)
    context,owners=compiler_owners(receipt)
    assert proof.check_compile_owners(owners,context,receipt)=={row['case'] for row in owners['commands']}


@pytest.mark.parametrize('poison',['reset','expired','early-compiler','nested-overclaim','early-capture','global-overclaim'])
def test_phase_receipt_rejects_timeout_reset_or_reallocation_before_retirement(poison):
    receipt=preparation_receipt()
    if poison=='reset':receipt['source_window']['start_seconds']=25
    elif poison=='expired':receipt['source_window']['end_seconds']=371
    elif poison=='early-compiler':receipt['timing']['packages'].update(start_seconds=20,elapsed_seconds=35)
    elif poison=='nested-overclaim':receipt['timing']['source-preparation']['slots']=2
    elif poison=='early-capture':receipt['timing']['capture']['start_seconds']=54
    elif poison=='global-overclaim':receipt['timing']['graphics']['slots']=3
    with pytest.raises(ValueError):proof.check_preparation(receipt)


@pytest.mark.parametrize('poison',['parent','expired','unretired','seed','overclaim','missing'])
def test_compiler_children_need_parent_containment_seed_retirement_and_real_slots(poison):
    receipt=preparation_receipt();context,owners=compiler_owners(receipt)
    row=owners['commands'][1]
    if poison=='parent':row['end_remaining_seconds']=310
    elif poison=='expired':row['end_remaining_seconds']=-1
    elif poison=='unretired':row['safe_to_release']=False
    elif poison=='seed':row['start_remaining_seconds']=336
    elif poison=='overclaim':row['slots']=2
    elif poison=='missing':owners['commands'].pop()
    with pytest.raises(ValueError):proof.check_compile_owners(owners,context,receipt)


@pytest.mark.parametrize('total',[1,2,3,4])
def test_actual_owned_phase_allocator_releases_prior_slots_without_resetting_source_cutoff(total):
    # Real existing allocator/families, with short synthetic retiring actions.
    # This proves phase admission, not a Windows process or graphics result.
    owner=runner_budget.OwnedBuilds(1000,100,100,1)
    started=time.monotonic();lock=threading.Lock();active=0;events={}
    def run(name,slots,family,cutoff):
        nonlocal active
        with lock:
            if name=='packages':
                assert {'runtime','graphics','reader','source-preparation'}<=events.keys()
                assert all(row['retired'] for row in events.values())
                assert cutoff==events['source-preparation']['cutoff']
                assert slots==total
            active+=slots;assert active<=total
            events[name]=dict(slots=slots,cutoff=cutoff,retired=False)
            if 'runtime' in events:
                nested=sum(row['slots'] for phase,row in events.items()
                           if phase in ('reader','source-preparation') and not row['retired'])
                assert nested<=events['runtime']['slots']
        time.sleep(.005)
        with lock:
            active-=slots;events[name]['retired']=True
    fields=proof.prepare_owned(run,owner,total,100,started)
    assert active==0 and set(events)=={'runtime','graphics','reader','source-preparation','packages'}
    window=fields['source_window']
    assert window['seconds_limit']==360 and 0<window['cutoff_seconds']-window['start_seconds']<=360
    assert window['cutoff_seconds']-window['start_seconds']==pytest.approx(360,rel=0,abs=1e-9)
    assert all(events[name]['slots']<=events['runtime']['slots'] for name in ('reader','source-preparation'))


def test_absolute_source_cutoff_survives_a_nonexact_relative_roundtrip(monkeypatch):
    import math
    # Concrete binary64 counterexample: serializing a delta then adding the
    # origin back raises this absolute deadline by one ULP.
    started=float.fromhex('0x1.04ba5bbfcd377p+7')
    began=float.fromhex('0x1.17f5b7337ffe4p+7')
    cutoff=math.nextafter(began+proof.SOURCE_SECONDS,-math.inf)
    assert started+(cutoff-started)>cutoff
    owner=runner_budget.OwnedBuilds(1000,100,100,1)
    monkeypatch.setattr(proof.time,'monotonic',lambda:began)
    seen={}
    def run(name,slots,family,cutoff):seen[name]=cutoff
    proof.prepare_owned(run,owner,4,100,started)
    assert seen['source-preparation']==seen['packages']==cutoff


@pytest.mark.parametrize('failure',['runtime','graphics','reader','source-preparation'])
def test_failed_preparation_family_never_admits_a_compiler_phase(failure):
    owner=runner_budget.OwnedBuilds(1000,100,100,1);seen=[];lock=threading.Lock()
    def run(name,slots,family,cutoff):
        with lock:seen.append(name)
        if name==failure:
            family.fail(name,'synthetic-retired-failure','selected preparation failed')
            raise RuntimeError('selected preparation failed')
        if family.first_fault is not None:
            raise RuntimeError('family already stopped')
    with pytest.raises(RuntimeError):proof.prepare_owned(run,owner,4,100,time.monotonic())
    assert 'packages' not in seen


def test_diagnostic_master_omits_only_attributes_and_passes_unchanged_artifact_guard(tmp_path):
    import development
    output=tmp_path/'output';folder=output/'evidence/links/source';base=folder/'base';base.mkdir(parents=True)
    # This is real tracked source inventory custody with a deliberately
    # different diagnostic child, not a source or native acceptance fixture.
    original=(ROOT/'samples/theta/counterorbit.nwgraph').read_bytes()
    (base/'counterorbit.nwgraph').write_bytes(original+b'\n# diagnostic custody control\n')
    manifest=proof.source.stage_master(base,folder/'master')
    proof.source.check_master(folder/'master',manifest)
    assert [row['path'] for row in manifest['omitted']]==['.gitattributes']
    assert not (folder/'master/.gitattributes').exists()
    revision=subprocess.check_output(['git','-C',str(ROOT),'rev-parse','HEAD'],text=True).strip()
    tree=subprocess.check_output(['git','-C',str(ROOT),'rev-parse','HEAD^{tree}'],text=True).strip()
    identity=dict(role='focused-tests',source_sha=revision,head_sha=revision,tree=tree,
                  repository='Bateriusz/nodewerk',run_id='synthetic-control',run_attempt='1')
    def receipt(code):
        (output/'focused-receipt.json').write_text(json.dumps(dict(schema='nodewerk-focused-tests-v1',
            identity=identity,exit_code=code,selection_failure=None)))
    for code in (1,0):
        receipt(code);development.validate_focused_evidence(output,identity,ROOT)
    # Restore the former leaked metadata. Both failed and successful adapted
    # source kits must still be rejected by the unmodified shared guard.
    metadata=folder/'master/.gitattributes'
    metadata.write_bytes((ROOT/'samples/theta/.gitattributes').read_bytes())
    receipt(1)
    with pytest.raises(ValueError,match='foreign or failed selection'):
        development.validate_focused_evidence(output,identity,ROOT)
    receipt(0)
    with pytest.raises(ValueError,match='not an exact tracked source kit'):
        development.validate_focused_evidence(output,identity,ROOT)
    metadata.unlink()
    foreign=folder/'master/foreign.json';foreign.write_text('{}')
    # Visible foreign source paths belong to the exact source inventory gate.
    development.validate_focused_evidence(output,identity,ROOT)
    with pytest.raises(ValueError,match='foreign diagnostic source member'):
        proof.source.check_master(folder/'master',manifest)
    foreign.unlink()
    path=folder/'master/theta.nwgraph';path.write_bytes(path.read_bytes()+b'\n')
    with pytest.raises(ValueError,match='source bytes differ'):
        proof.source.check_master(folder/'master',manifest)


def test_validation_receipt_cannot_be_substituted_for_another_process_role():
    context=dict(source_sha='a'*40,run_id='synthetic-receipt-custody')
    identity={**context,'validation_owner':'seed'}
    with proof.validation.Reuse(ROOT,identity) as reuse:
        pass
    record=reuse.receipt();sources=proof.validation.files(ROOT)
    proof.validation.check_receipt(record,identity,sources)
    for role in ('capture','source-preparation','direct-1080p','edit-uv'):
        with pytest.raises(ValueError,match='foreign receipt'):
            proof.validation.check_receipt(record,{**context,'validation_owner':role},sources)


def test_stopped_direct_compile_keeps_hidden_ordinary_temporary_output_private(tmp_path,monkeypatch,program):
    import development
    import nodewerkc
    _,tools,identity,_,_=program
    scratch=tmp_path/'scratch';out=scratch/'evidence';(out/'packages').mkdir(parents=True)
    graph=out/'source/base/counterorbit.nwgraph';graph.parent.mkdir(parents=True);graph.write_text('owned diagnostic input\n')
    working=tmp_path/'compiler-owner';working.mkdir();monkeypatch.chdir(working)
    observed=[]
    def stopped(args):
        # Model the ordinary CLI's actual temporary-directory placement when
        # its process stops before TemporaryDirectory cleanup can run. This
        # is a path/custody control, never a successful compiler witness.
        assert args[0]=='compile-package'
        destination=Path(args[2]);observed.append(destination)
        temporary=destination.parent/'.nw03-raster-partial';temporary.mkdir()
        (temporary/'unfinished.dxil').write_bytes(b'unaccepted partial output')
        return 7
    monkeypatch.setattr(nodewerkc,'main',stopped)
    with pytest.raises(ValueError,match='ordinary CLI failed'):
        proof.compile_case('direct-1080p',scratch,tmp_path/'cache',tools,identity,
                           proof.focused.guard.Deadline(time.monotonic()+10,'stopped compile control'))
    assert observed==[working/'direct-1080p/scene.nwp']
    assert (working/'direct-1080p/.nw03-raster-partial/unfinished.dxil').is_file()
    assert not (out/'packages/direct-1080p/scene.nwp').exists()
    record=json.loads((out/'packages/direct-1080p/compile-reuse.json').read_bytes())
    assert record['status']=='stopped' and record['compiler_calls']==0
    assert 'ordinary CLI failed' in (out/'packages/direct-1080p/compile.log').read_text()
    development.validate_focused_evidence(scratch,identity,ROOT)
