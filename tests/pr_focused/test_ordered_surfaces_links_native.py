"""Disposable negative/custody controls; synthetic programs are not GPU evidence."""
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import gzip
import json
from pathlib import Path
import struct
import sys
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
