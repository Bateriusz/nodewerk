"""Rebind the exact closed-section Windows archive and compare its Common output to source pixels.

Only the original, authorized fixture closure is opened. Capture input is the
actual NWP extracted from the PE (no duplicate shader compilation for readback).
"""
import argparse
import hashlib
import json
import math
import os
import shutil
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import zlib

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools/ci'))
from cube_delivery import _load
import film_pe
import nw03_compiler as compiler
import nw13_film
import nw20_composition
import nw23_dxr
import nwp_package
import product_plan
from section_loft_proof import CONTROL,SCORE,stage
W,H=1920,1080
SIZE=16*W*H
TICKS=(0,7200)
SOURCE=('fixtures/section_loft/vessel.nwgraph','fixtures/whole_film/signal.nwgraph',
        'fixtures/whole_film/signal.song.json','fixtures/whole_film/sopho-b-control-00.json')
SHA=lambda data:hashlib.sha256(data).hexdigest()


def require(truth,reason):
    if not truth:raise ValueError(reason)


def inputs(plan,root=ROOT):
    require(plan.get('section_loft_proof') is True and plan['jobs'][product_plan.WHOLE_FILM_JOB] is True,
            'closed-section control was not selected')
    def git(*args):return subprocess.check_output(['git',*args],cwd=root)
    require(git('rev-parse','HEAD').decode().strip()==plan['revision'] and
            git('rev-parse','HEAD^{tree}').decode().strip()==plan['tree'],'wrong closed-section checkout')
    observed={}
    for path in SOURCE:
        row=git('ls-tree','-z','HEAD','--',path)
        meta,name=row.rstrip(b'\0').split(b'\t');mode,kind,oid=meta.decode().split()
        raw=_load(root/path,2*1024*1024)
        require(name.decode()==path and (mode,kind)==('100644','blob') and raw==git('cat-file','blob',oid),
                'untracked or changed closed-section source: '+path)
        observed[path]={'blob':oid,'sha256':SHA(raw)}
    return observed


def coordinates():
    # Fixed high-resolution samples span the vessel, both side silhouettes,
    # its upper/lower contour, and guaranteed clear background in both views.
    return [(x,y) for y in (144,252,385,470,540,633,719,835,961)
            for x in (100,460,652,769,855,917,962,1047,1105,1207,1315,1570,1810)]


def check_pixels(raw,oracle,tick):
    require(len(raw)==SIZE,'incomplete Common RGBA32F frame')
    samples=coordinates();count=0;worst=0.
    for x,y in samples:
        expected=oracle.render_crop(tick,(x,y,x+1,y+1))
        actual=struct.unpack_from('<4f',raw,16*(W*y+x))
        err=max(abs(a-b) for a,b in zip(actual,expected))
        require(all(math.isfinite(a) for a in actual) and actual[3]==1.0 and err<=.015,
                f'Common readback differs from independent source at tick {tick}, pixel {x},{y}: {actual}, {expected}')
        count+=1;worst=max(err,worst)
    # Independent verifier also inspects every channel (and every alpha),
    # rather than treating a sparse preview or self-reported digest as a frame.
    for rgba in struct.iter_unpack('<4f',raw):
        if not (rgba[3]==1. and all(math.isfinite(v) for v in rgba[:3])):
            raise ValueError('Common output contains invalid alpha or nonfinite color')
    return {'tick':tick,'pixels':W*H,'checked_against_source':count,'max_abs_error':worst,'rgba32f_sha256':SHA(raw)}


def oracle(child=CONTROL):
    doc=compiler.load_graph(child);node,=compiler._reachable_shader_roots(doc)
    return nw13_film.FrameOracle(doc,node)


def exact_frame(raw):
    dz=zlib.decompressobj()
    out=dz.decompress(raw,SIZE+1)
    require(len(out)==SIZE and dz.eof and not dz.unused_data and not dz.unconsumed_tail,
            'invalid bounded closed-section readback stream')
    return out


def native_frame(reader,package,tick,cap,*,extent=(W,H),timeout=240,raw_stats=False):
    cap.mkdir();stats=cap/'stats.json'
    width,height=extent;size=16*width*height
    subprocess.run([str(reader.resolve()),'--package',str(package),'--allow-software-adapter','--tick',str(tick),
                    '--width',str(width),'--height',str(height),'--capture-dir',str(cap),'--stats-json',str(stats)],
                   check=True,timeout=timeout)
    row=json.loads(_load(stats,131072));require(row.get('fence_retired') is True and row.get('session_renders')==1
           and row.get('adapter_identity_queried') is True and row.get('package_sha256')==SHA(package.read_bytes()),
           'readback has no retired graphics submission, exact package or adapter identity')
    raw=_load(cap/f'tick_{tick}.rgba32f',size)
    require(len(raw)==size,'incomplete native readback')
    if raw_stats:return raw,row
    return raw,{'adapter_id':[row['adapter_vendor_id'],row['adapter_device_id']],
                'software':row['adapter_is_software'],'fence_retired':True}


def capture(directory,exe,reader):
    """Use a separate stock PackagePlayer consumer; nothing is added to the release EXE."""
    if sys.platform!='win32':raise ValueError('Common readback requires Windows')
    package=film_pe.embedded_package(exe.read_bytes())
    proof=[]
    with tempfile.TemporaryDirectory() as work:
        work=Path(work);p=work/'embedded.nwp';p.write_bytes(package);ref=oracle()
        for tick in TICKS:
            raw,stats=native_frame(reader,p,tick,work/f'cap-{tick}')
            proof.append({**check_pixels(raw,ref,tick),**stats})
            (directory/f'common-{tick}.rgba32f.zlib').write_bytes(zlib.compress(raw,6))
    require(proof[0]['rgba32f_sha256']!=proof[1]['rgba32f_sha256'],'two views returned the same output')
    return proof


EDGE_TICKS={'taper':(0,7200),'offset':(0,),'thin-offset':(0,7200),'live-phase':(0,)}
LONG_SLOPE='long-slope'
TRANSFORM_SCALE='transformed-scale'
COMPOSED_CHAIN='composed-chain'
REJECTED=(LONG_SLOPE,TRANSFORM_SCALE,COMPOSED_CHAIN)
EDGE_PIXELS=tuple((x,y) for y in (527,539,552) for x in (941,959,978))


def edge_source(child,case):
    """Generate an ordinary editable child from the committed control; no special shader."""
    doc=compiler.load_graph(child);node,=compiler._reachable_shader_roots(doc)
    scene=json.loads(node.params['scene'][0]);cameras=scene['cameras'][0]['shots']
    if case=='taper':
        rows=[[-.82,0,0,.0004,.3],[-.3,0,0,.0004,.3],[.2,0,0,.7,.3],[.8,0,0,.7,.3]]
        views=(([2,-.5,0],[0,-.5,0]),([.3,-.5,2],[.3,-.5,0]))
    elif case in ('offset','thin-offset'):
        v=131072;rx=.01 if case=='thin-offset' else .375;rows=[[v,v,v,rx,.5],[v+1,v,v,rx,.5]]
        scene['objects'][0]['transform']={'position':[-v,-v,-v]}
        views=(([0,.5,2.4],[0,.5,0]),([2,.5,0],[0,.5,0]))
    elif case=='live-phase':
        rows=[[0,0,0,1.3e-6,.002],[1.6,0,0,1.3e-6,.002]]
        scene['bounds']={'minimum':[-6]*3,'maximum':[6]*3}
        vessel=scene['objects'][0];vessel['transform']={'rotation':[0,0,17881]}
        vessel['tracks']=[{'channel':'transform.position','value_type':'vec3','keys':[
            {'tick':0,'value':[0,0,0],'interpolation':'step'},
            {'tick':9599,'value':[0,.001,0],'interpolation':'linear'}]}]
        # Authored location of the narrow solid at local Y=1.3; pixel 959/539
        # is deliberately centered on it. Old Common missed this foreground.
        views=[([1.137005619281228,-.6302525063202141,.15],
                [1.13704544502925,-.6302923320682362,0])]*2
        for shot in cameras:shot['projection']['far']=.2
    elif case==TRANSFORM_SCALE:
        rows=[[0,0,0,.01,.5],[1,0,0,.01,.5]]
        scene['objects'][0]['transform']={'scale':[2**-16,1,1]}
        views=(([2,.5,0],[0,.5,0]),([0,.5,2],[0,.5,0]))
    elif case==COMPOSED_CHAIN:
        rows=[[0,0,0,1.3e-5,.002],[.02,0,0,1.3e-5,.002]]
        scene['bounds']={'minimum':[-6]*3,'maximum':[6]*3}
        vessel=scene['objects'][0];vessel.update(parent='joint_256',transform={'position':[-4,0,0]})
        scene['objects'].append(dict(id='fixed_root',geometry='marker',material='celadon',transform={'position':[4.,0,0]}))
        parent='fixed_root'
        for i in range(1,257):
            name=f'joint_{i:03d}';track={'channel':'transform.position','value_type':'vec3','keys':[
                {'tick':0,'value':[-1e-7,0,0],'interpolation':'linear'},
                {'tick':9599,'value':[-1.2e-7,0,0],'interpolation':'linear'}]}
            scene['objects'].append(dict(id=name,geometry='marker',material='celadon',parent=parent,tracks=[track]));parent=name
        views=[([-2.56e-5,.01,.15],[1.4225748022054386e-5,.009960174251977946,0])]*2
        for shot in cameras:shot['projection']['far']=.2
    elif case==LONG_SLOPE:
        rows=[[-65536,-65536,0,.015625,.015625],[65536,65536,0,.015625,.015625]]
        views=(([2,0,0],[0,0,0]),([0,0,2],[0,0,0]))
    else:raise ValueError('unknown closed-section edge fixture')
    for shot,(position,target) in zip(cameras,views):
        shot.update(position=position,target=target)
    lines=child.read_text(encoding='utf-8').splitlines()
    def replace(name,value):
        i,=[i for i,line in enumerate(lines) if line.startswith('  param '+name+' ')]
        lines[i]='  param '+name+' '+value
    if case in (COMPOSED_CHAIN,'live-phase'):
        production=json.loads(node.params['production'][0]);production['rendering'].update(epsilon=1e-5,max_distance=.22,max_steps=32)
        replace('production',json.dumps(json.dumps(production,separators=(',',':'),sort_keys=True)))
    if case==COMPOSED_CHAIN:
        idx=lines.index('  input geometry vessel_sections.out');lines[idx]='  input geometry library.out'
        lines.extend(('node marker_base nw.geom.sphere@1.0.0 frequency=initialization','  param radius 0.0002',
                      'node marker nw.geom.translate@1.0.0 frequency=initialization','  input child marker_base.out',
                      '  param offset 0 0 -3','node library nw.geom.union@1.0.0 frequency=initialization',
                      '  input a vessel_sections.out','  input b marker.out'))
    replace('sections',json.dumps(rows,separators=(',',':')))
    replace('scene',json.dumps(json.dumps(scene,separators=(',',':'),sort_keys=True)))
    child.write_text('\n'.join(lines)+'\n',encoding='utf-8',newline='\n')


def edge_pixels(raw):
    return [struct.unpack_from('<4f',raw,16*(W*y+x)) for x,y in EDGE_PIXELS]


def check_edge(pixels,ref,case,tick):
    require(len(pixels)==len(EDGE_PIXELS),'incomplete edge witnesses')
    for (x,y),actual in zip(EDGE_PIXELS,pixels):
        expected,depth,_=ref.sample(tick,(x,y,x+1,y+1))
        wanted=not ((case=='taper' and tick==7200) or (case=='thin-offset' and tick==0 and x!=959))
        if case=='live-phase':wanted=(x,y)==(959,539)
        require(math.isfinite(depth[0])==wanted,'incorrect CPU edge reference membership')
        require(isinstance(actual,(list,tuple)) and len(actual)==4 and actual[3]==1. and
                all(type(v) in (float,int) and math.isfinite(v) for v in actual) and
                max(abs(a-b) for a,b in zip(actual,expected))<=.015,
                f'Common edge mismatch: {case}/{tick} at {x},{y}: returned {actual}, source {expected}')


def rejected_source(tmp,case=LONG_SLOPE):
    require(case in REJECTED,'unknown rejection control')
    parent=stage(tmp/(case+'-input'));child=parent.parent/CONTROL.name;edge_source(child,case)
    doc,errors=compiler.parse_graph_text(child.read_text(encoding='utf-8'),source_name=child.name)
    codes=[e['code'] for e in errors if 'section precision exceeds' in e.get('message','')]
    require(codes==['invalid_geometry_precision'],'unresolvable cross-section passed the authoring boundary')
    return parent,{'source_sha256':SHA(child.read_bytes()),'diagnostic':codes[0]}


def export_private(graph,target,scratch,dxc,cache,*,options=(),development=False):
    """Compile where auxiliary .export/ files are harmless; copy only the product."""
    if target.parent.resolve()==scratch.resolve() or target.exists():raise ValueError('unsafe proof staging destination')
    product=scratch/target.name
    subprocess.run([sys.executable,str(ROOT/'tools/nodewerkc.py'),'export',str(graph),str(product),'--dxc',dxc,
                    '--cache-dir',str(cache),*options,*(['--allow-unpinned-dxc'] if development else [])],check=True)
    shutil.copyfile(product,target)


def edge_proof(directory,dxc,reader):
    results={}
    with tempfile.TemporaryDirectory() as tmp:
        tmp=Path(tmp)
        for case,ticks in EDGE_TICKS.items():
            parent=stage(tmp/case);child=parent.parent/CONTROL.name;edge_source(child,case);ref=oracle(child)
            package=directory/f'edge-{case}.nwp'
            export_private(parent,package,tmp,dxc,tmp/'cache')
            rows=[]
            for tick in ticks:
                raw,_=native_frame(reader,package,tick,tmp/f'{case}-{tick}')
                pixels=edge_pixels(raw);check_edge(pixels,ref,case,tick);rows.append({'tick':tick,'pixels':pixels})
            results[case]=rows
        for case in REJECTED:
            parent,rejected=rejected_source(tmp,case);denied=tmp/(case+'.nwp')
            proc=subprocess.run([sys.executable,str(ROOT/'tools/nodewerkc.py'),'export',str(parent),str(denied),
                                 '--dxc',dxc,'--cache-dir',str(tmp/'cache')],capture_output=True,timeout=120)
            require(proc.returncode!=0 and not denied.exists() and
                    b'section precision exceeds' in proc.stdout+proc.stderr,'unresolvable closed-section export did not fail cleanly')
            results[case]=rejected
    return results


def verify_edges(directory,results):
    require(isinstance(results,dict) and set(results)==set(EDGE_TICKS)|set(REJECTED),'missing edge case')
    with tempfile.TemporaryDirectory() as tmp:
        tmp=Path(tmp)
        for case in REJECTED:
            _,rejected=rejected_source(tmp,case);require(results[case]==rejected,'wrong rejected-source witness')
        for case,ticks in EDGE_TICKS.items():
            parent=stage(tmp/case);child=parent.parent/CONTROL.name;edge_source(child,case);ref=oracle(child)
            rebind(_load(directory/f'edge-{case}.nwp',16*1024**2),edge=case)
            rows=results[case]
            require(isinstance(rows,list) and [r.get('tick') for r in rows]==list(ticks),'wrong edge proof windows')
            for row,tick in zip(rows,ticks):check_edge(row['pixels'],ref,case,tick)


def rebind(raw,*,development=False,edge=None):
    with tempfile.TemporaryDirectory() as work:
        parent=stage(Path(work)/'source')
        if edge:edge_source(parent.parent/CONTROL.name,edge)
        doc=compiler.load_graph(parent)
        film=nw20_composition.read(doc);model=nwp_package.decode_package(raw,allow_dev=development)
        require(len(film.clips)==2 and film.score_end==film.end==9600 and SHA(film.score)==SCORE,'incorrect control timeline')
        if not development:require(compiler.load_pinned_dxc_version(ROOT) in model.capability.toolchain_dxc_version,'unrecognized Common compiler')
        # Re-lower all reachable child geometry, frame commands, graph semantic
        # identity, shader-source hashes, score and overlay; never trust the receipt.
        nw23_dxr.ordinary_sources(doc,film,model,(W,H),generic=True)
        return model.capability.compiler_fingerprint


def check_members(directory,*,sealed):
    expected={'section-loft.exe','section-loft.nwp','receipt.json',*(f'common-{t}.rgba32f.zlib' for t in TICKS),
              *(f'edge-{case}.nwp' for case in EDGE_TICKS)}
    if sealed:expected.add('ci-payload.json')
    require({p.name for p in directory.iterdir()}==expected,'unexpected or missing closed-section artifact member')


def verify(directory,plan):
    source=inputs(plan);check_members(directory,sealed=True)
    exe=_load(directory/'section-loft.exe',64*1024**2);raw=_load(directory/'section-loft.nwp',16*1024**2)
    require(film_pe.embedded_package(exe)==raw,'PE differs from independent package')
    fp=rebind(raw)
    rc=json.loads(_load(directory/'receipt.json',131072));src=rc.get('source_files')
    require(src==source and rc.get('shader_fingerprint')==fp and rc.get('control')==SHA(CONTROL.read_bytes()) and
            rc.get('before')==rc.get('restored')==SHA(raw) and rc.get('after_station_edit')!=rc['before'] and
            isinstance(rc.get('after_station_edit'),str) and len(rc['after_station_edit'])==64 and
            rc.get('score')==SCORE and rc.get('exe_sha256')==SHA(exe) and rc.get('package_bytes')==len(raw) and
            rc.get('studio_cli_each_exact') is True,'closed-section receipt inconsistent with source package')
    require(rc['native']=={'--verify-assets':'NW_FILM_ASSETS=verified cues:2 titles:0 score_end:9600 presentation_end:9600',
                           '--verify-transport':'NW_FILM_TRANSPORT=natural segments:2 score_end:9600 presentation_end:9600'},
            'incomplete native transport or asset contract')
    verify_edges(directory,rc.get('edge_cases'))
    ref=oracle();views=rc.get('common_views')
    require(isinstance(views,list) and len(views)==len(TICKS),'missing two Common views')
    both=[]
    for tick,row in zip(TICKS,views):
        body=exact_frame(_load(directory/f'common-{tick}.rgba32f.zlib',SIZE+65536))
        result=check_pixels(body,ref,tick)
        require(all(row.get(k)==v for k,v in result.items() if k!='max_abs_error') and
                isinstance(row.get('max_abs_error'),(float,int)) and abs(result['max_abs_error']-row['max_abs_error'])<1e-6 and
                row.get('fence_retired') is True and type(row.get('software')) is bool and
                isinstance(row.get('adapter_id'),list) and len(row['adapter_id'])==2 and all(type(v)is int for v in row['adapter_id']),
                'returned Common frame differs from Windows/source evidence')
        both.append(result['rgba32f_sha256'])
    require(len(set(both))==2,'identical Common views')
    return {'fingerprint':fp,'score_sha256':SCORE,'verified_common_rgba32f':both}


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('mode',choices=['verify']);ap.add_argument('directory',type=Path)
    args=ap.parse_args();plan=json.loads(os.environ['PLAN']);product_plan.check(plan);print(json.dumps(verify(args.directory,plan)))
