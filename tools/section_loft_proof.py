"""Reproduce the ordinary Studio/CLI and optional native Windows loft control.

No alternative compiler or shader entry. Produces a separate, reusable fixture,
never overwrites the original control or reuses a stale delivery directory.
"""
from pathlib import Path
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

import film_pe
import nw08_editor
import nwp_package
ROOT=Path(__file__).resolve().parents[1]
SIGNAL=ROOT/'fixtures/whole_film'
CONTROL=ROOT/'fixtures/section_loft/vessel.nwgraph'
SCORE="d9ad0c033a09fb8bf5facd05f63f448eda0aea7928c2ebfeef42f5f172a2376b"
sha=lambda b:hashlib.sha256(b).hexdigest()


def stage(folder):
    folder.mkdir()
    for name in ('signal.song.json','sopho-b-control-00.json'):
        shutil.copyfile(SIGNAL/name,folder/name)
    shutil.copyfile(CONTROL,folder/CONTROL.name)
    source=(SIGNAL/'signal.nwgraph').read_text(encoding="utf-8")
    if source.count('"lantern.production.json"')!=2:
        raise ValueError("two source windows of the ordinary fixture expected")
    graph=folder/'section-loft.nwgraph'
    graph.write_text(source.replace('"lantern.production.json"','"vessel.nwgraph"'),encoding="utf-8",newline="\n")
    return graph


def check_native(exe, expected):
    actual=film_pe.embedded_package(exe.read_bytes())
    if actual!=expected:
        raise ValueError("independent CLI NWP differs from Windows EXE package")
    output={}
    for arg,prefix in [('--verify-assets','NW_FILM_ASSETS=verified'),('--verify-transport','NW_FILM_TRANSPORT=natural')]:
        p=subprocess.run([str(exe.resolve()),arg],capture_output=True,timeout=60,check=True)
        lines=(p.stdout+p.stderr).decode('utf-8',errors='replace').splitlines()
        match=[line for line in lines if line.startswith(prefix)]
        if len(match)!=1 or 'score_end:9600 presentation_end:9600' not in match[0]:
            raise ValueError(f"{arg}: no exact whole-film native success: {lines}")
        output[arg]=match[0]
    return output


def proof(out,dxc,*,development=False,windows=False,build_dir=None,reader=None):
    if out.exists():raise ValueError("proof destination must be new")
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as work:
        work=Path(work);graph=stage(work/'source');child=graph.parent/CONTROL.name
        original=child.read_bytes()
        def export(tag):
            fn=work/(tag+'.nwp')
            subprocess.run([sys.executable,str(ROOT/'tools/nodewerkc.py'),'export',str(graph),str(fn),'--dxc',dxc,
                '--cache-dir',str(work/'cache'),*(['--allow-unpinned-dxc'] if development else [])],check=True)
            data=fn.read_bytes();model=nwp_package.decode_package(data)
            if sha(model.audio_song)!=SCORE:raise ValueError('fixture score changed')
            s=work/(tag+'-studio')
            nw08_editor.GraphEditorSession.open(graph).export(s,dxc_executable=dxc,allow_unpinned_dxc=development,cache_dir=work/'cache')
            saved,=s.glob('*.nwp')
            if saved.read_bytes()!=data:raise ValueError("Studio and CLI package differ")
            return data
        baseline=export('before');editor=nw08_editor.GraphEditorSession.open(child)
        rows=json.loads(editor.node('vessel_sections').params['sections'][0]);rows[2][4]=.39
        result=editor.set_parameter('vessel_sections','sections',[json.dumps(rows,separators=(',',':'))])
        if not result.valid:raise ValueError(f"Studio edit rejected: {result}")
        editor.save(child)
        if nw08_editor.GraphEditorSession.open(child).semantic_digest!=result.semantic_digest:
            raise ValueError("changed station did not survive reopen")
        changed=export('changed')
        if changed==baseline:raise ValueError("section edit was lost on native export")
        child.write_bytes(original);restored=export('restored')
        if baseline!=restored:raise ValueError("restored NWP not exact")
        receipt={'control':sha(original),'before':sha(baseline),'after_station_edit':sha(changed),'restored':sha(restored),
                 'score':SCORE,'package_bytes':len(restored),'studio_cli_each_exact':True}
        if windows:
            if development or sys.platform!='win32':raise ValueError("native proof requires Windows and pinned DXC")
            exe=out/'section-loft.exe'
            args=['--film-build-dir',str(build_dir)] if build_dir else []
            subprocess.run([sys.executable,str(ROOT/'tools/nodewerkc.py'),'export',str(graph),str(exe),
                            '--dxc',dxc,'--cache-dir',str(work/'cache'),*args],check=True)
            import section_loft_delivery as delivery
            if reader is None:raise ValueError("two native Common readbacks require the stock Studio preview host")
            plan=json.loads(os.environ['PLAN']);delivery.product_plan.check(plan)
            receipt.update(native=check_native(exe,restored),exe_sha256=sha(exe.read_bytes()),
                           source_files=delivery.inputs(plan),shader_fingerprint=delivery.rebind(restored),
                           common_views=delivery.capture(out,exe,reader),edge_cases=delivery.edge_proof(out,dxc,reader))
        (out/'section-loft.nwp').write_bytes(restored)
        (out/'receipt.json').write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf-8',newline='\n')
        return receipt


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('out',type=Path);p.add_argument('--dxc',required=True)
    p.add_argument('--windows',action='store_true');p.add_argument('--film-build-dir',type=Path)
    p.add_argument('--development-dxc',action='store_true');p.add_argument('--common-reader',type=Path)
    a=p.parse_args();print(json.dumps(proof(a.out,a.dxc,development=a.development_dxc,windows=a.windows,build_dir=a.film_build_dir,reader=a.common_reader),indent=2))
