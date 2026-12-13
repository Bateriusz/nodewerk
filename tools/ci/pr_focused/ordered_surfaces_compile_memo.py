"""Disposable exact-program reuse inside ordinary public compiler calls.

One owned seed writer retires before its complete byte manifest is published.
Each later owner copies that immutable seed into its private mutable root.
No source/role/identity override is supplied to the graph compiler. A hit is
revalidated DXIL for the exact source, options and authenticated tool files.
"""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import shutil
from threading import Lock

import nw03_compiler as compiler
import film_point_shadow_casters
import film_convex_fields

MAX_ENTRIES, MAX_FILE, MAX_BYTES = 1024, 4*1024**2, 128*1024**2
SEAL = 'seed.json'
VERSION = '1.8.2407.7'


def need(condition,reason):
    if not condition:raise ValueError('ordered source program memo: '+reason)


def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def tools_identity(tools):
    result = {name:tools[name]['sha256'] for name in ('dxc','dxcompiler.dll','dxil.dll')}
    need(all(type(v) is str and len(v)==64 and all(c in '0123456789abcdef' for c in v) for v in result.values()),
         'incomplete authenticated executable/library identities')
    return result


def binding_for(shader,tools,qualified_shader_model=None):
    binding=dict(hlsl=shader.hlsl,hlsl_sha256=sha256(shader.hlsl.encode()).hexdigest(),
        entry=shader.entry_point,target=shader.target,family=shader.family,group=list(shader.thread_group),
        optimization='O2',pin=compiler.PINNED_DXC_VERSION,qualified_shader_model=qualified_shader_model,
        tools=tools_identity(tools))
    need(binding['hlsl_sha256']==shader.hlsl_sha256 and len(shader.hlsl.encode())<=MAX_FILE,
         'source identity or bounded source differs')
    return binding


def key_for(shader,tools):
    return sha256(canonical(binding_for(shader,tools))).hexdigest()


def result_valid(result,blob,binding,tools):
    validation=compiler.validate_dxil_container(blob,allow_test_container=False,reject_debug_reflection=True,
        **({'qualified_shader_model':binding['qualified_shader_model']} if binding['qualified_shader_model'] else {}))
    need(set(result)=={'validation','measured_dxc_version','dxc_executable','hlsl_sha256','is_test_container','dxc_flags'} and
         validation==result['validation'] and not validation.get('is_test_container') and
         validation['shader_model']==binding['target'] and result['hlsl_sha256']==binding['hlsl_sha256'] and
         result['dxc_executable']==tools['dxc']['path'] and result['measured_dxc_version']==VERSION and
         result['is_test_container'] is False and result['dxc_flags']==['-T',binding['target'],'-E',binding['entry'],
             '-HV','2021','-O2','-Qstrip_reflect','-Qstrip_debug'],'cached result/options are invalid')


def records(root,identity,tools):
    verify_seed(root,identity,tools)
    result={}
    for path in sorted(root.glob('*.dxil')):
        metadata=json.loads(path.with_suffix('.json').read_bytes());blob=path.read_bytes()
        need(set(metadata)=={'binding','bytes','sha256','result'} and
             metadata['bytes']==len(blob) and metadata['sha256']==sha256(blob).hexdigest() and
             path.stem==sha256(canonical(metadata['binding'])).hexdigest(),'seed source/blob binding differs')
        binding=metadata['binding']
        need(binding['tools']==tools_identity(tools) and binding['optimization']=='O2' and
             binding['pin']==compiler.PINNED_DXC_VERSION and binding['qualified_shader_model'] is None and
             binding['hlsl_sha256']==sha256(binding['hlsl'].encode()).hexdigest(),'seed options/source are foreign')
        result_valid(metadata['result'],blob,binding,tools)
        result[path.stem]=metadata
    return result


def inventory(root):
    files = sorted((p for p in root.iterdir() if p.name != SEAL),key=lambda p:p.name)
    need(len(files) <= 2*MAX_ENTRIES and all(p.is_file() and not p.is_symlink() and
        p.suffix in ('.json','.dxil') and len(p.stem)==64 and all(c in '0123456789abcdef' for c in p.stem)
        and 0 < p.stat().st_size <= MAX_FILE for p in files),'invalid bounded program inventory')
    need(sum(p.stat().st_size for p in files) <= MAX_BYTES,'program inventory exceeds bounded bytes')
    stems = {p.stem for p in files}
    need(all({p.suffix for p in files if p.stem==key} == {'.json','.dxil'} for key in stems),
         'incomplete program/blob pair')
    return [dict(path=p.name,bytes=p.stat().st_size,sha256=digest(p)) for p in files]


def seal(root,identity,tools):
    need(not (root/SEAL).exists(),'seed already sealed')
    data = dict(version=1,identity=identity,tools=tools_identity(tools),files=inventory(root))
    (root/SEAL).write_bytes(canonical(data)+b'\n')
    return digest(root/SEAL)


def verify_seed(root,identity,tools):
    path=root/SEAL
    need(path.is_file() and not path.is_symlink() and path.stat().st_size<=2*1024**2,'missing bounded seed seal')
    data=json.loads(path.read_bytes())
    need(data==dict(version=1,identity=identity,tools=tools_identity(tools),files=inventory(root)),
         'foreign, poisoned or incomplete immutable program seed')
    return digest(path)


def clone(seed,destination,identity,tools):
    before=verify_seed(seed,identity,tools)
    need(not destination.exists(),'mutable program root must be fresh')
    shutil.copytree(seed,destination)
    need(verify_seed(destination,identity,tools)==before and verify_seed(seed,identity,tools)==before,
         'seed changed during immutable transfer')
    return before


class Memo:
    def __init__(self,root,identity,tools,original):
        self.root=Path(root);self.identity=identity;self.tools=tools;self.original=original
        self.root.mkdir(exist_ok=True)
        self.seed=verify_seed(self.root,identity,tools) if (self.root/SEAL).exists() else None
        self.seed_files={r['path']:r for r in json.loads((self.root/SEAL).read_bytes())['files']} if self.seed else {}
        self.calls=[]
        self.lock=Lock();self.key_locks={}

    def __call__(self,shader,output_path,*,dxc_executable,optimization='O2',
                 pinned_dxc_version=compiler.PINNED_DXC_VERSION,allow_unpinned_dxc=False,
                 allow_test_payloads=False,qualified_shader_model=None):
        # Record every API entry, including rejected options, separately from
        # actual compiler misses. The direct-UHD negative requires zero entries.
        call=dict(mode='rejected');self.calls.append(call)
        need(str(dxc_executable)==self.tools['dxc']['path'] and optimization=='O2' and
             pinned_dxc_version==compiler.PINNED_DXC_VERSION and not allow_unpinned_dxc and not allow_test_payloads and
             qualified_shader_model in (None,shader.target),'nonordinary compiler options')
        film_point_shadow_casters.require_shader(shader,optimization)
        film_convex_fields.require_shader(shader,optimization)
        binding=binding_for(shader,self.tools,qualified_shader_model)
        key=sha256(canonical(binding)).hexdigest()
        with self.lock:
            lock=self.key_locks.setdefault(key,Lock())
        with lock:
            return self._call(call,key,binding,shader,output_path,dxc_executable,qualified_shader_model)

    def _call(self,call,key,binding,shader,output_path,dxc_executable,qualified_shader_model):
        meta_path,blob_path=self.root/(key+'.json'),self.root/(key+'.dxil')
        exists=meta_path.exists() or blob_path.exists()
        if exists:
            need(meta_path.is_file() and blob_path.is_file() and not meta_path.is_symlink() and not blob_path.is_symlink() and
                 0<meta_path.stat().st_size<=MAX_FILE and 0<blob_path.stat().st_size<=MAX_FILE,'incomplete cached program')
            for path in (meta_path,blob_path):
                if path.name in self.seed_files:
                    record=self.seed_files[path.name]
                    need(record==dict(path=path.name,bytes=path.stat().st_size,sha256=digest(path)),
                         'immutable seed entry changed after cloning')
            metadata=json.loads(meta_path.read_bytes());blob=blob_path.read_bytes()
            need(set(metadata)=={'binding','bytes','sha256','result'} and metadata['binding']==binding and
                 metadata['bytes']==len(blob) and metadata['sha256']==sha256(blob).hexdigest(),'cached source/blob mismatch')
            result=deepcopy(metadata['result']);result['blob']=blob
            result_valid(metadata['result'],blob,binding,self.tools)
            output_path=Path(output_path);output_path.parent.mkdir(parents=True,exist_ok=True)
            output_path.write_bytes(blob)
            output_path.with_suffix('.hlsl').write_text(shader.hlsl,encoding='utf-8')
            call['mode']='hit'
        else:
            call['mode']='compile-failed'
            result=self.original(shader,output_path,dxc_executable=dxc_executable,optimization='O2',
                pinned_dxc_version=compiler.PINNED_DXC_VERSION,allow_unpinned_dxc=False,allow_test_payloads=False,
                qualified_shader_model=qualified_shader_model)
            blob=result['blob']
            need(0<len(blob)<=MAX_FILE and result['hlsl_sha256']==binding['hlsl_sha256'] and
                 result['measured_dxc_version']==VERSION,'unqualified compiler result')
            metadata=dict(binding=binding,bytes=len(blob),sha256=sha256(blob).hexdigest(),
                          result={k:v for k,v in result.items() if k!='blob'})
            result_valid(metadata['result'],blob,binding,self.tools)
            need(len(canonical(metadata))<=MAX_FILE,'program metadata exceeds bound')
            blob_path.write_bytes(blob);meta_path.write_bytes(canonical(metadata)+b'\n')
            call['mode']='compile'
        call.update(key=key,entry=shader.entry_point,target=shader.target,hlsl_sha256=binding['hlsl_sha256'],
                    blob_sha256=sha256(blob).hexdigest(),blob_bytes=len(blob))
        return result

    def receipt(self):
        files=inventory(self.root)
        return dict(identity=self.identity,tools=tools_identity(self.tools),seed_sha256=self.seed,
            api_calls=len(self.calls),hits=sum(r['mode']=='hit' for r in self.calls),
            compiler_calls=sum(r['mode'] in ('compile','compile-failed') for r in self.calls),calls=self.calls,
            final_entries=len(files)//2,final_bytes=sum(r['bytes'] for r in files))
