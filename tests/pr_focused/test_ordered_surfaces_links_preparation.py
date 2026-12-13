"""Disposable prerequisite, progress-custody and compile-priority controls.

Temporary tool bytes exercise real filesystem/hash/source receipt admission;
they are never executed and are not represented as a native qualification.
"""
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'tools'),str(ROOT/'tools/ci'),str(ROOT/'tools/ci/pr_focused')]
import nw03_compiler as compiler
import ordered_surfaces_links_native as proof

ENV=('NW_CI_SHARED_DIGEST_HELPER','NW_CI_SHARED_DIGEST_SHA256','NW_CI_SHARED_DIGEST_SOURCE')


def read(path):
    return json.loads(path.read_bytes())


@pytest.fixture
def runtime(tmp_path,monkeypatch):
    head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True,timeout=10).strip()
    context=dict(repository='Bateriusz/nodewerk',source_sha=head,head_sha=head,
                 run_id='runtime-transfer-control',run_attempt='1',base_sha='b'*40,
                 validation_owner='test')
    evidence=tmp_path/'evidence';evidence.mkdir();(evidence/'validation').mkdir()
    descriptors={}
    for name in ('dxc.exe','dxcompiler.dll','dxil.dll','nw_graph_cli.exe'):
        path=tmp_path/name;path.write_bytes(('inert test-only tool receipt: '+name+'\n').encode())
        descriptors[name]=dict(path=str(path.resolve()),sha256=sha256(path.read_bytes()).hexdigest())
    # Keep prepared_tools and verify_tools real. Only the unavailable external
    # Windows compiler's fixed pin is represented by explicit inert fixture bytes.
    monkeypatch.setattr(proof.neutral,'FIXED_DXC_EXE',descriptors['dxc.exe']['sha256'])
    prepared=dict(identity=context,tools=dict(files={k:descriptors[k] for k in proof.focused.DXC_FILES}),
                  nw02=descriptors['nw_graph_cli.exe'])
    (tmp_path/'runtime.json').write_text(json.dumps(prepared)+'\n')
    tools=proof.neutral.prepared_tools(prepared)
    return tmp_path,context,tools


@pytest.mark.parametrize('inherited',[False,True])
def test_current_checkout_and_actual_helper_bytes_pass_stock_transfer_and_restore_env(runtime,monkeypatch,inherited):
    scratch,context,tools=runtime
    for name in ENV:
        if inherited:monkeypatch.setenv(name,'previous-'+name)
        else:monkeypatch.delenv(name,raising=False)
    before={name:os.environ.get(name) for name in ENV};calls=[]
    original=proof.focused.guard.verify_tools
    def observe(selected,deadline=None):
        calls.append((deepcopy(selected),deadline.expires,time.monotonic()))
        return original(selected,deadline)
    monkeypatch.setattr(proof.focused.guard,'verify_tools',observe)
    cutoff=time.monotonic()+15
    with proof.authenticated_runtime(scratch,context,cutoff) as selected:
        assert selected==tools
        assert compiler._ci_shared_digest_binary()==Path(tools['nw02']['path'])
        assert os.environ[ENV[1]]==tools['nw02']['sha256']
        assert os.environ[ENV[2]]==context['source_sha']
    assert {name:os.environ.get(name) for name in ENV}==before
    assert len(calls)==2 and calls[0][1]==cutoff
    assert all(selected==tools for selected,_,_ in calls)
    assert calls[1][1] <= cutoff+proof.EVIDENCE_SECONDS
    assert calls[1][1] <= calls[1][2]+proof.EVIDENCE_SECONDS


@pytest.mark.parametrize('mode,reason',[('source','foreign source'),('hash','SHA-256 mismatch'),
                                      ('incomplete','incomplete shared graph digest receipt')])
def test_stock_helper_gate_rejects_foreign_source_hash_and_incomplete_transfer(runtime,monkeypatch,mode,reason):
    scratch,context,tools=runtime
    with proof.authenticated_runtime(scratch,context,time.monotonic()+15):
        with monkeypatch.context() as scoped:
            if mode=='source':scoped.setenv(ENV[2],'0'*40)
            elif mode=='hash':scoped.setenv(ENV[1],'0'*64)
            else:scoped.delenv(ENV[1])
            with pytest.raises(compiler.CompilerError,match=reason):
                compiler._ci_shared_digest_binary()
        assert compiler._ci_shared_digest_binary()==Path(tools['nw02']['path'])


@pytest.mark.parametrize('mode',['identity','compiler-pin','helper-hash'])
def test_foreign_runtime_is_rejected_before_body_and_environment_transfer(runtime,monkeypatch,mode):
    scratch,context,_=runtime;path=scratch/'runtime.json';value=read(path)
    if mode=='identity':value['identity']['run_attempt']='foreign'
    elif mode=='compiler-pin':value['tools']['files']['dxc.exe']['sha256']='0'*64
    else:value['nw02']['sha256']='0'*64
    path.write_text(json.dumps(value)+'\n')
    for name in ENV:monkeypatch.setenv(name,'untouched-'+name)
    before={name:os.environ[name] for name in ENV};acted=[]
    with pytest.raises(ValueError):
        with proof.authenticated_runtime(scratch,context,time.monotonic()+15):
            acted.append(True)
    assert not acted and {name:os.environ[name] for name in ENV}==before


@pytest.mark.parametrize('mode',['helper-bytes','yielded-tools','runtime-record'])
def test_changed_prerequisite_is_rejected_on_exit_and_env_always_restored(runtime,monkeypatch,mode):
    scratch,context,tools=runtime
    for name in ENV:monkeypatch.delenv(name,raising=False)
    with pytest.raises(ValueError,match='changed'):
        with proof.authenticated_runtime(scratch,context,time.monotonic()+15) as selected:
            assert compiler._ci_shared_digest_binary()==Path(tools['nw02']['path'])
            if mode=='helper-bytes':Path(tools['nw02']['path']).write_bytes(b'changed actual helper bytes')
            elif mode=='yielded-tools':selected['nw02']['sha256']='0'*64
            else:
                value=read(scratch/'runtime.json');value['identity']['run_id']='changed'
                (scratch/'runtime.json').write_text(json.dumps(value)+'\n')
    assert all(name not in os.environ for name in ENV)


def test_body_failure_remains_primary_when_exit_hash_check_also_fails(runtime,monkeypatch):
    scratch,context,tools=runtime
    for name in ENV:monkeypatch.setenv(name,'inherited-'+name)
    before={name:os.environ[name] for name in ENV};causal=RuntimeError('first causal work failure')
    with pytest.raises(RuntimeError) as observed:
        with proof.authenticated_runtime(scratch,context,time.monotonic()+15):
            Path(tools['nw02']['path']).write_bytes(b'changed after original work began')
            raise causal
    assert observed.value is causal
    assert any('nw02' in note and 'changed' in note for note in getattr(causal,'__notes__',[]))
    assert {name:os.environ[name] for name in ENV}==before


@pytest.mark.parametrize('phase,action',[('source-preparation','prepare_packages'),
    ('packages','packages'),('capture','capture')])
def test_every_dependent_phase_uses_the_stock_helper_scope(runtime,monkeypatch,phase,action):
    scratch,context,tools=runtime;observed=[]
    monkeypatch.setattr(proof.focused,'focused_context',lambda selector:context)
    def external_work(folder,cutoff):
        assert folder==scratch and cutoff>time.monotonic()
        observed.append(compiler._ci_shared_digest_binary())
    # Substitute only the external export/capture work; use the real phase,
    # prerequisite context, numeric scope and resulting validation receipt.
    monkeypatch.setattr(proof,action,external_work)
    before={name:os.environ.get(name) for name in ENV}
    proof.windows_phase(phase,scratch,time.monotonic()+15)
    assert observed==[Path(tools['nw02']['path'])]
    assert {name:os.environ.get(name) for name in ENV}==before
    receipt=read(scratch/'evidence/validation'/(phase+'.json'))
    assert receipt['status']=='closed' and receipt['identity']['validation_owner']==phase


@pytest.mark.parametrize('worker',['seed','direct-1080p'])
def test_package_workers_transfer_same_stock_helper_and_seed_is_master_only(runtime,monkeypatch,worker):
    scratch,context,tools=runtime;workdir=scratch/'worker';workdir.mkdir();monkeypatch.chdir(workdir)
    monkeypatch.setattr(proof.focused,'focused_context',lambda selector:context)
    observed=[];cache_actions=[]
    def external_compile(case,folder,cache,selected,identity,work):
        assert folder==scratch and selected==tools and identity==context
        assert compiler._ci_shared_digest_binary()==Path(tools['nw02']['path'])
        observed.append(case)
    monkeypatch.setattr(proof,'compile_case',external_compile)
    monkeypatch.setattr(proof.memo,'clone',lambda *args:cache_actions.append('clone'))
    monkeypatch.setattr(proof.memo,'seal',lambda *args:cache_actions.append('seal'))
    before={name:os.environ.get(name) for name in ENV}
    proof.package_worker(worker,scratch,time.monotonic()+15)
    assert observed==(['master-1080p'] if worker=='seed' else ['direct-1080p'])
    assert cache_actions==(['seal'] if worker=='seed' else ['clone'])
    assert {name:os.environ.get(name) for name in ENV}==before
    receipt=read(scratch/'evidence/validation'/(worker+'.json'))
    assert receipt['status']=='closed' and receipt['identity']['validation_owner']==worker


def test_atomic_start_success_and_failed_owner_snapshots_are_complete_independent_bytes(runtime):
    scratch,context,_=runtime;destination=scratch/'evidence/compile-owners.json'
    command=dict(case='seed',slots=4,start_remaining_seconds=280.)
    commands=[command]
    proof.atomic_compile_owners(scratch,context,commands)
    initial=destination.read_bytes()
    assert read(destination)==dict(identity=context,commands=[command])
    command.update(end_remaining_seconds=200.,safe_to_release=True,status='succeeded',returncode=0)
    assert destination.read_bytes()==initial
    proof.atomic_compile_owners(scratch,context,commands)
    completed=destination.read_bytes()
    assert read(destination)==dict(identity=context,commands=commands)
    commands.append(dict(case='master-1440p',slots=1,start_remaining_seconds=198.,end_remaining_seconds=0.,
                         safe_to_release=True,status='failed',returncode=1,failure='unchanged deadline'))
    assert destination.read_bytes()==completed
    proof.atomic_compile_owners(scratch,context,commands)
    assert read(destination)==dict(identity=context,commands=commands)
    assert not (scratch/'.compile-owners-next.json').exists()
    assert sorted(p.name for p in (scratch/'evidence').iterdir())==['compile-owners.json','validation']


def test_interrupted_atomic_replacement_keeps_last_evidence_exact_and_temp_private(runtime,monkeypatch):
    scratch,context,_=runtime;destination=scratch/'evidence/compile-owners.json'
    commands=[dict(case='seed',slots=4,start_remaining_seconds=280.)]
    proof.atomic_compile_owners(scratch,context,commands);last=destination.read_bytes()
    commands[0].update(status='succeeded',safe_to_release=True,returncode=0,end_remaining_seconds=200.)
    original=os.replace;seen=[]
    def interrupted(source,target):
        source,target=Path(source),Path(target)
        assert source.parent==scratch and not source.is_relative_to(scratch/'evidence')
        assert target==destination and destination.read_bytes()==last
        assert read(source)==dict(identity=context,commands=commands)
        seen.append(source)
        raise OSError('injected interruption before replacement')
    monkeypatch.setattr(os,'replace',interrupted)
    with pytest.raises(OSError,match='interruption'):
        proof.atomic_compile_owners(scratch,context,commands)
    assert destination.read_bytes()==last and len(seen)==1 and seen[0].is_file()
    assert all(not p.name.startswith('.') for p in (scratch/'evidence').rglob('*'))
    monkeypatch.setattr(os,'replace',original)
    proof.atomic_compile_owners(scratch,context,commands)
    assert read(destination)==dict(identity=context,commands=commands) and not seen[0].exists()


def test_oversized_progress_inventory_is_rejected_without_touching_last_snapshot(runtime):
    scratch,context,_=runtime;destination=scratch/'evidence/compile-owners.json'
    proof.atomic_compile_owners(scratch,context,[]);last=destination.read_bytes()
    with pytest.raises(ValueError,match='inventory exceeds'):
        proof.atomic_compile_owners(scratch,context,[dict(case='seed')]*(len(proof.cases())+1))
    assert destination.read_bytes()==last and not (scratch/'.compile-owners-next.json').exists()


def test_linked_priority_changes_only_compile_queue_not_closed_case_or_capture_chronology():
    expected=('direct-1080p','master-1080p','subtract-disabled','background-disabled',
        'edit-light','edit-shell-count','edit-shell-extrusion','edit-uv','edit-body-level',
        'edit-body-scale','edit-image','edit-model','reentry','direct-1440p','master-1440p',
        'master-2160p','wrong-endpoint')
    before=deepcopy(proof.cases());queue=tuple(proof.post_seed_cases())
    assert tuple(before)==expected and proof.cases()==before
    assert len(before)==17 and sum(len(case['ticks']) for case in before.values())==proof.FRAME_COUNT==35
    assert queue[:3]==('master-1440p','master-2160p','reentry')
    assert len(queue)==len(set(queue))==15
    assert set(queue)==set(before)-{'master-1080p','wrong-endpoint'}
    assert queue[3:]==tuple(case for case in expected if case not in {*queue[:3],'master-1080p','wrong-endpoint'})
