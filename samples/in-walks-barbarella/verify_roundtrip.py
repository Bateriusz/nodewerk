"""Non-destructive Studio/CLI full-package round trip, with the supplied real DXC."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import project


def verify(dxc, allow_unpinned):
    import film_scene_table
    import nw08_editor
    import nwp_package

    def decode(path):
        raw = path.read_bytes()
        model = nwp_package.decode_package(raw)
        tables = [p.value for p in model.parameters if p.type == 'film_scene_v1']
        project.require(len(tables)==len(project.CHAPTERS) and all(film_scene_table.validate(t) for t in tables),
                        'invalid native scene table sequence')
        def fov(table):
            offset=film_scene_table.HEADER.unpack_from(table)[20]
            return film_scene_table.SHOT.unpack_from(table,offset)[13]
        return dict(nwp=project.SHA(raw), bytes=len(raw), scenes=[project.SHA(t) for t in tables],
                    fov=[fov(t) for t in tables], score=project.SHA(model.audio_song))


    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        source = project.prepare(work/'source')
        parent_bytes = source.read_bytes()
        picture = source.with_name('the_violet_arcade.nwgraph')
        picture_bytes = picture.read_bytes()
        def export(tag):
            cli = work/(tag+'.nwp')
            subprocess.run([sys.executable, str(project.SDK/'tools/nodewerkc.py'), 'export',
                            str(source), str(cli), '--dxc', dxc, '--cache-dir', str(work/'cache'),
                            *(['--allow-unpinned-dxc'] if allow_unpinned else [])],
                           stdout=subprocess.DEVNULL, check=True)
            out = work/(tag+'-studio')
            nw08_editor.GraphEditorSession.open(source).export(
                out, dxc_executable=dxc, allow_unpinned_dxc=allow_unpinned, cache_dir=work/'cache')
            saved, = out.glob('*.nwp')
            first, second = decode(cli), decode(saved)
            project.require(first == second and first['score'] == project.SCORE_SHA, 'CLI/Studio or score mismatch')
            return first
        first = export('intact')
        child = nw08_editor.GraphEditorSession.open(picture)
        scene = json.loads(child.node('film').params['scene'][0])
        bronze = next(m for m in scene['materials'] if m['id']=='bronze')
        bronze['roughness'] = .73
        crest = next(o for o in scene['objects'] if o['id']=='comet_comet_crest')
        crest['transform']['rotation'][2] -= 5
        head = next(o for o in scene['objects'] if o['id']=='b_head')
        head['tracks'][0]['keys'][1]['value'][1] += 2
        cue = next(c for c in scene['cues'] if c['id']=='independent_exit')
        cue['tick'] += 800
        scene['cameras'][0]['shots'][0]['projection']['fov_degrees'] = 41
        original_digest = child.semantic_digest
        edit = child.set_parameter('film', 'scene', [json.dumps(scene,sort_keys=True,separators=(',',':'))])
        project.require(edit.valid and edit.semantic_digest != original_digest, 'edit was not accepted')
        child.save(picture)
        reopened = nw08_editor.GraphEditorSession.open(picture)
        project.require(reopened.semantic_digest == edit.semantic_digest and source.read_bytes() == parent_bytes,
                        'child save failed to survive reopen or changed parent')
        changed = export('edited')
        project.require(first['fov'][6]==34 and changed['fov'][6]==41 and
                        [i for i,(a,b) in enumerate(zip(first['scenes'],changed['scenes'])) if a!=b]==[6],
                        'native scene table did not reflect the Studio edit')
        picture.write_bytes(picture_bytes)
        project.require(export('restored')==first, 'restoring source failed to reproduce the native package')
        return dict(intact=first, edited=changed, restored=first)


if __name__ == '__main__':
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument('--dxc',required=True)
    args.add_argument('--allow-unpinned-dxc',action='store_true',
                      help='optional development comparison; never used for Windows release')
    a=args.parse_args()
    print(json.dumps(verify(a.dxc,a.allow_unpinned_dxc),indent=2))
