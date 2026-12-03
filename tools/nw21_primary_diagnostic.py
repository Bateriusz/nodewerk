"""Generate offline shader alternatives for a separate, opt-in Cube diagnostic target.

Bind every variant to the real normal export by recompiling the primary and
matching its DXIL. No regular export, shader, or production executable uses
this tool. Diagnostic-orientation/filter packages supplied by the sibling probe
contribute only the two allowed AO dispatches of c_pre_d, never a new graph.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, fields, replace
from hashlib import sha256
from pathlib import Path
import tempfile

import nw03_compiler as compiler
import nw20_composition as composition
import nw20_whole_film as whole
import nwp_package as nwp

ROOT = Path(__file__).resolve().parents[1]
PARTITION_CLIPS = ('c_pre_d', 'c_pre_e', 'c_post_aa', 'c_post_ab')
AO_MODES = {'bypass': (83, 84), 'orientation': (83,), 'taps': (84,)}
VARIANTS = ('trace-witness', 'near-first')
# Renderer's order is Y, X, Z. Reflection is already part of tracePartition's
# emitted local ray. Preserve ORIGINAL replica and event IDs for seam ties.
ORDER_ANCHOR = '    [loop] for(uint replica=0u;replica<PARTITION_TILES;replica++){'
CELL_END = 'replica/(partitionRepeats.x*partitionRepeats.y));'
SHADE = 'color=direct(FILM_OBJECT_ARG hit,ray,t,stateBase);'
# Witness retains the expensive nearest *covered* hit and data consumed by both
# shading and post-processing. Not photometrically comparable to normal output.
# Keep full distance/normal stores unchanged; stamp position, object, local hit
# and (if present) candidate tint in color so DXC cannot drop the tracked fields.
WITNESS = ('color=frac(abs(hit.position)*0.0009765625+abs(hit.localHit)*0.03125+'
           'float3(0.125,0.25,0.5)*(1u+hit.objectId));')


def one(s, old, new):
    if s.count(old) != 1:
        raise ValueError(f'expected exactly one probe anchor: {old}')
    return s.replace(old, new)


def variant_source(src, mode):
    if mode == 'trace-witness':
        w = WITNESS
        if 'uint sliceTint;' in src:
            w += 'color.x=frac(color.x+0.125*hit.sliceTint);'
        return one(src, SHADE, w)
    if mode != 'near-first':
        raise ValueError('unsupported partition diagnostic')
    # Enumerate candidate tiles nearer along each local axis first. Slab
    # tests and cut math, closed-interval tests and stable tie rules are
    # literally unchanged. Not enabled in any production package.
    a = src.index('bool tracePartition(')
    b = src.index('bool traceObject(',a)
    part = src[a:b]
    direction = 'float3(-localRay.x,localRay.yz)' if 'float3 d=float3(-localRay.x,localRay.yz);' in part else 'localRay'
    part = one(part, ORDER_ANCHOR, '    [loop] for(uint order=0u;order<PARTITION_TILES;order++){\n        uint replica=order;')
    part = one(part, CELL_END, CELL_END + '\n        float3 traversalRay='+direction+';\n'
               '        if(traversalRay.x<0)cell.x=partitionRepeats.x-1u-cell.x;\n'
               '        if(traversalRay.y<0)cell.y=partitionRepeats.y-1u-cell.y;\n'
               '        if(traversalRay.z<0)cell.z=partitionRepeats.z-1u-cell.z;\n'
               '        replica=cell.y+partitionRepeats.y*(cell.x+partitionRepeats.x*cell.z);')
    return src[:a]+part+src[b:]


@dataclass(frozen=True)
class Delta:
    mode: str
    id: int
    original: str
    blob: bytes


def digest(b):
    return sha256(b).hexdigest()


def ao_delta(base, candidate, mode):
    if mode not in AO_MODES:
        raise ValueError('unexpected AO mode')
    for f in fields(base):
        if f.name not in ('shaders', 'capability') and getattr(base,f.name)!=getattr(candidate,f.name):
            raise ValueError(f'{mode}: unexpected package change: {f.name}')
    for f in fields(base.capability):
        if f.name not in ('compiler_fingerprint','profile_fingerprint') and getattr(base.capability,f.name)!=getattr(candidate.capability,f.name):
            raise ValueError(f'{mode}: unexpected capability change: {f.name}')
    if len(base.shaders)!=len(candidate.shaders):
        raise ValueError(f'{mode}: shader count changed')
    changes=[]
    for a,b in zip(base.shaders,candidate.shaders,strict=True):
        if a==b: continue
        if a.shader_id not in AO_MODES[mode] or replace(b,blob=a.blob)!=a:
            raise ValueError(f'{mode}: unexpected changed shader: {a.shader_id}')
        changes.append(Delta('ao-'+mode,a.shader_id,digest(a.blob),b.blob))
    return changes


def write_header(path, package_sha, modes, changes):
    out=['#pragma once','#include <array>','#include <cstddef>','#include <cstdint>',
         'namespace nw21probe {',
         f'inline constexpr char packageSha[]="{package_sha}";',
         'struct Change {const char* mode; unsigned id; const char* original; const char* replaced; const std::uint8_t* bytes; std::size_t count;};']
    literals={}
    for d in changes:
        sha=digest(d.blob)
        if sha in literals: continue
        name=f'code_{len(literals)}'
        literals[sha]=name
        out.append(f'inline constexpr std::uint8_t {name}[]={{')
        out.extend(','.join(str(v) for v in d.blob[i:i+32])+',' for i in range(0,len(d.blob),32))
        out.append('};')
    out.append('inline constexpr const char* modes[]={'+','.join(f'"{m}"' for m in modes)+'};')
    out.append(f'inline constexpr std::array<Change,{len(changes)}> changes{{{{')
    for d in changes:
        sha=digest(d.blob); name=literals[sha]
        out.append(f'{{"{d.mode}",{d.id},"{d.original}","{sha}",{name},sizeof({name})}},')
    out.extend(['}};','}'])
    path.write_text('\n'.join(out)+'\n',encoding='ascii',newline='\n')


def prepare(assets, header, dxc, ao_dir, dev):
    raw=(assets/'the_cube.nwp').read_bytes()
    base=nwp.decode_package(raw,allow_dev=dev)
    profile=next(int.from_bytes(p.value,'little') for p in base.parameters if p.name=='nw05.present.height')
    modes=['baseline']; changes=[]
    if ao_dir is not None:
        if (ao_dir/'baseline/the_cube.nwp').read_bytes()!=raw:
            raise ValueError('AO baseline does not match the ordinary export')
        modes.append('ao-baseline')
        for mode in AO_MODES:
            candidate=nwp.decode_package((ao_dir/mode/'the_cube.nwp').read_bytes(),allow_dev=dev)
            d=ao_delta(base,candidate,mode)
            if set(x.id for x in d)!=set(AO_MODES[mode]) and (mode=='bypass' or profile==1440):
                raise ValueError(f'{mode}: missing expected shader differences')
            modes.append('ao-'+mode); changes.extend(d)
    if profile==2160:
        modes.extend(VARIANTS)
        document=compiler.load_graph(ROOT/composition.GRAPH)
        film=composition.read(document)
        with tempfile.TemporaryDirectory() as tmp:
            for i,clip in enumerate(film.clips):
                if clip.label not in PARTITION_CLIPS: continue
                # Select exact first clip shader ID from real dispatch schedule.
                blocks=[j for j,op in enumerate(base.frame) if op.opcode=='frame.select_cue']
                start=blocks[i]; end=(blocks+[len(base.frame)])[i+1]
                dispatches=[op.operands[-1].value for op in base.frame[start:end] if op.opcode=='frame.dispatch']
                records={s.shader_id:s for s in base.shaders}
                ids=[sid for sid in dispatches if records[sid].entry_point=='CSMain']
                if len(ids)!=1: raise ValueError('ambiguous CSMain binding')
                sid,=ids
                _,_,shaders,_=whole.scene_program(clip,i,16+i,sid,(3840,2160))
                shader=shaders[0]
                def compile_(source, name):
                    return compiler.compile_generated_shader(replace(shader,hlsl=source),Path(tmp)/(name+'.dxil'),
                        dxc_executable=str(dxc),optimization='O2',pinned_dxc_version=compiler.load_pinned_dxc_version(ROOT),
                        allow_unpinned_dxc=dev)['blob']
                if compile_(shader.hlsl,'normal')!=records[sid].blob:
                    raise ValueError(f'{clip.label}: compiler result differs from the packaged shader')
                for m in VARIANTS:
                    blob=compile_(variant_source(shader.hlsl,m),m)
                    if blob==records[sid].blob: raise ValueError(f'{clip.label}: no compiled diagnostic change')
                    changes.append(Delta(m,sid,digest(records[sid].blob),blob))
                print(f'{clip.label}: primary {sid}, exact baseline DXIL {digest(records[sid].blob)}')
    if len(modes)==1: raise ValueError('no diagnostic variants were requested for this profile')
    header.parent.mkdir(parents=True,exist_ok=True)
    write_header(header,digest(raw),modes,changes)
    print(f'{profile}p: wrote {len(changes)} shader deltas for {modes}; base NWP {digest(raw)}')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--assets',type=Path,required=True)
    p.add_argument('--header',type=Path,required=True)
    p.add_argument('--dxc',type=Path,required=True)
    p.add_argument('--ao-dir',type=Path)
    p.add_argument('--allow-unpinned-dxc',action='store_true',help='local development only')
    a=p.parse_args()
    prepare(a.assets,a.header,a.dxc,a.ao_dir,a.allow_unpinned_dxc)
