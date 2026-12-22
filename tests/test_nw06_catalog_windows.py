"""Declared-window proof only, entirely on owned files and generated fixtures."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import nw06_catalog_ingress as I
import nw06_catalog_windows as W

HEADER=(b'nwgraph 1\nprofile nw.common.d3d12.fl12_0.sm6_0.v1 '
        b'sha256:v1:d2c53aeaebb76024b3ec89f59814a00e84aaa5131e190a802ede0a956302e17a\n')
GRAPH_ATTR=b' frequency=initialization residency=logical\n'
DECL=b'0'*64


def root(cues):
    def node(name,op,body=b''):
        return b'node '+name+b' nw.film.'+op+b'@1.0.0'+GRAPH_ATTR+body
    rows=[node(b'clock',b'clock',b'param rate 48000\nparam width 1920\nparam height 1080\n'),
          node(b'begin',b'clip_begin'),node(b'title',b'title_begin')]
    prev=b'begin'
    for i,(name,count,offset) in enumerate(cues):
        ident=b'clip_'+str(i).encode()
        rows.append(node(ident,b'clip',b'param label "'+ident+b'"\nparam production "'+name+
                         b'"\nparam duration '+str(count).encode()+
                         b'\nparam local_start '+str(offset).encode()+b'\ninput previous '+prev+b'.out\n'))
        prev=ident
    rows.extend((node(b'score',b'score',b'param source "clock.song.json"\nparam sha256 "'+DECL+b'"\n'),
                 node(b'compose',b'compose',b'input clock clock.out\ninput clips '+prev+
                      b'.out\ninput titles title.out\ninput score score.out\n')))
    return HEADER+b''.join(rows)


def leaf(ticks=64):
    # A structural fixture, intentionally NOT an admitted cage/scene. RPT7
    # producer geometry and all JSON field meanings stay outside this proof.
    txt=b'''setting nw06_output_width 1920
setting nw06_output_height 1080
node screen nw.render.present@1.0.0 frequency=frame residency=gpu
  input image raster.image
node raster nw.render.raster_passes@11.0.0 frequency=frame residency=gpu
  param duration_ticks TICKS
  param content_aspect 4 3
  param draw_groups "{}"
  param rgb_filter "{}"
  param screen_layers "{}"
  input camera camera.out
  input mesh_0 mesh.out
  input material_0 mat.out
  input scene_0 scene.out
  input light_0 light.out
node camera nw.camera.tracked@4.0.0 frequency=frame residency=cpu
  param recipe "{}"
node mesh nw.residency.generate_mesh@1.0.0 frequency=initialization residency=gpu
  input mesh cage.out
node cage nw.mesh.indexed_cage@2.0.0 frequency=initialization residency=logical
  param recipe "{}"
node mat nw.material.raster_pass@3.0.0 frequency=frame residency=cpu
  param coordinates uv0
  param uv_scale 1 1 1
  param uv_rotation 0 0 0
  param uv_translation 0 0 0
  param diffuse 1 1 1
  param ambient 0 0 0
  param emissive 0 0 0
  param blend replace
  param depth read_write
  param cull back
  param specular 0 0 0
  param specular_power 1
  param specular_mode off
  param normal_mode source
  param light_mask 1
  input texture tex.out
node tex nw.residency.generate_texture@1.0.0 frequency=initialization residency=gpu
  input texture image.out
node image nw.texture.layered@2.0.0 frequency=initialization residency=logical
  param recipe "{}"
node scene nw.residency.generate_instances@1.0.0 frequency=initialization residency=gpu
  input scene pose.out
node pose nw.scene.affine@7.0.0 frequency=initialization residency=cpu
  param transforms "{}"
node light nw.light.directional@4.0.0 frequency=frame residency=cpu
  param direction 0 0 -1
  param color 1 1 1
  param ambient 0 0 0
  param amplitude 1
  param specular 0 0 0
  param mask 1
'''
    return HEADER+txt.replace(b'TICKS',str(ticks).encode())


def silent(total):
    return json.dumps({'format':'nw13.instrument-sequence','version':2,'tick_rate_hz':48000,
        'duration_ticks':total,'instruments':[{'id':'tone','waveform':'sine','gain':0,'pan':0,'seed':4,
         'filter':{'type':'one_pole_lowpass','cutoff_hz':8000},
         'envelope':{'attack_ticks':24,'decay_ticks':0,'sustain':1,'release_ticks':48}}],
        'tracks':[{'id':'clock_only','bus':'music','notes':[{'tick':0,'duration':24,
          'instrument':'tone','frequency_millihz':330000,'velocity':0}]}]}).encode()


@contextmanager
def project(cues=((b'a.nwgraph',64,0),), leaves=None):
    if leaves is None:leaves={b'a.nwgraph':leaf()}
    with tempfile.TemporaryDirectory() as td:
        folder=Path(td)
        for k,v in leaves.items():(folder/k.decode()).write_bytes(v)
        (folder/'root.nwgraph').write_bytes(root(cues))
        (folder/'clock.song.json').write_bytes(silent(sum(n for _,n,_ in cues)))
        fd=os.open(folder,os.O_DIRECTORY|os.O_CLOEXEC)
        try:
            yield folder,fd
        finally:
            os.close(fd)


@unittest.skipUnless(hasattr(os,'O_PATH') and Path('/proc/self/fd').is_dir(),'Linux pinned local read')
class WindowDeclaration(unittest.TestCase):
    def witness(self,fd,**kw):
        return W.check_declared(fd,b'root.nwgraph',**kw)

    def test_one_declared_pass_per_owner_and_one_check_per_occurrence(self):
        names=((b'a.nwgraph',32,5),(b'b.nwgraph',1,9),(b'a.nwgraph',16,48))
        leaves={b'a.nwgraph':leaf(64),b'b.nwgraph':leaf(10)}
        with project(names,leaves) as (folder,fd):
            before=sorted((p.name,p.read_bytes()) for p in folder.iterdir())
            operator=I._operators;seen=[]
            def trace(raw,g,is_root,graph,projection=None):
                seen.append((hashlib.sha256(raw).digest(),is_root,projection is not None))
                return operator(raw,g,is_root,graph,projection)
            with patch.object(I,'_operators',new=trace):
                result=self.witness(fd)
            self.assertEqual(len(seen),3)
            self.assertEqual([x[1:] for x in seen],[(True,False),(False,True),(False,True)])
            self.assertEqual(result.status,'rpt7-declared-window-checked')
            self.assertEqual([(x.source_end,x.member_ordinal,x.cue_ordinal) for x in result.windows],
                             [(64,1,0),(10,2,1),(64,1,2)])
            self.assertEqual([(x.local_start,x.local_end) for x in result.cues],[(5,37),(9,10),(48,64)])
            self.assertTrue(all((x.authored_width,x.authored_height)==(1920,1080) for x in result.windows))
            self.assertEqual(result.members[2][3],'rpt7-declaration-owner')
            self.assertEqual(result.declared_score_sha256,'0'*64)
            self.assertEqual(I.census(fd,b'root.nwgraph').status,'source-window-pending')
            self.assertEqual(before,sorted((p.name,p.read_bytes()) for p in folder.iterdir()))
            self.assertFalse(any(k in sys.modules for k in ('nodewerkc','nw03_compiler',
                                                            'nw06_catalog_cert','nw20_whole_film')))

    def test_window_overrun_refuses_before_freeze_and_no_fallback(self):
        cases=[(9,2),(10,1),(11,1)]
        for offset,count in cases:
            cues=((b'a.nwgraph',32,0),(b'b.nwgraph',count,offset))
            with self.subTest(offset=offset,count=count),project(cues,{b'a.nwgraph':leaf(),b'b.nwgraph':leaf(10)}) as (_,fd):
                with patch.object(I,'_clock',side_effect=AssertionError) as clock, patch.object(I,'_make_receipt') as freeze:
                    with self.assertRaisesRegex(I.Refusal,'declared source window overrun'):
                        self.witness(fd)
                    clock.assert_not_called();freeze.assert_not_called()
        # At END_MAX, check by subtraction rather than wrap or truncate.
        with project(((b'a.nwgraph',32,I.END_MAX-32),),{b'a.nwgraph':leaf(I.END_MAX)}) as (_,fd):
            self.assertEqual(self.witness(fd).cues[0].local_end,I.END_MAX)

    def test_unknown_renderer_and_wrong_selected_owner_never_get_authority(self):
        original=leaf()
        wrong=[
            original.replace(b'@11.0.0',b'@12.0.0'),
            original.replace(b'raster.image',b'raster.out'),
            original.replace(b'raster.image',b'camera.out'),
            original.replace(b'input light_0',b'input light_1'),
            original.replace(b'light.out',b'camera.out'),
            original.replace(b'nw.camera.tracked@4.0.0',b'nw.camera.tracked@3.0.0'),
            original.replace(b'param draw_groups "{}"\n',b''),
            original.replace(b'frequency=frame residency=gpu',b'frequency=initialization residency=gpu',1),
            original+b'node stray nw.camera.tracked@4.0.0 frequency=frame residency=cpu\nparam recipe "{}"\n',
            original+b'node second nw.render.present@1.0.0 frequency=frame residency=gpu\ninput image raster.image\n',
        ]
        for data in wrong:
            with self.subTest(data=data[:30]),project(leaves={b'a.nwgraph':data}) as (_,fd):
                with self.assertRaises(I.Refusal):self.witness(fd)
        # G2a remains lexical and pending; only W fails closed for this graph.
        unsupported=original.replace(b'@11.0.0',b'@10.0.0').replace(b'param draw_groups "{}"\n',b'')
        with project(leaves={b'a.nwgraph':unsupported}) as (_,fd):
            self.assertEqual(I.census(fd,b'root.nwgraph').status,'source-window-pending')
            with self.assertRaisesRegex(I.Refusal,'unsupported window leaf operator'):self.witness(fd)

    def test_mixed_unsupported_second_peer_is_terminal_without_partial_witness(self):
        unsupported=leaf().replace(b'@11.0.0',b'@10.0.0').replace(b'param draw_groups "{}"\n',b'')
        names=((b'a.nwgraph',32,0),(b'b.nwgraph',32,0))
        with project(names,{b'a.nwgraph':leaf(),b'b.nwgraph':unsupported}) as (_,fd):
            self.assertEqual(len(I.census(fd,b'root.nwgraph').cues),2)
            with patch.object(I,'_make_receipt',side_effect=AssertionError) as freeze:
                with self.assertRaisesRegex(I.Refusal,'unsupported window leaf operator'):
                    self.witness(fd)
                freeze.assert_not_called()

    def test_nw06_pair_and_canonical_integer_only(self):
        original=leaf()
        malformed=[original.replace(b'duration_ticks 64',b'duration_ticks '+v)
                   for v in (b'0',b'064',b'-64',b'+64',b'64.0',b'64 65',b'"64"',b'4294967295')]
        malformed.extend((
            original.replace(b'setting nw06_output_height 1080\n',b''),
            original.replace(b'setting nw06_output_width 1920',b'setting nw06_output_width 3840'),
            original+b'setting nw07_output_width 1920\n',
            original.replace(b'setting nw06_output_width 1920',b'setting nw06_output_width "1920"'),
            original.replace(b'duration_ticks 64\n',b'duration_ticks 64\nparam duration_ticks 63\n'),
        ))
        for data in malformed:
            with project(leaves={b'a.nwgraph':data}) as (_,fd):
                with self.assertRaises(I.Refusal):self.witness(fd)

    def test_distinct_snapshot_not_digest_or_reopened_path(self):
        with project() as (folder,fd):
            original=os.open
            old=folder/'a.nwgraph'
            def changed(path,flags,*a,**kw):
                new=original(path,flags,*a,**kw)
                if path==b'a.nwgraph':
                    old.rename(folder/'old.nwgraph')
                    old.write_bytes(leaf(10))
                return new
            with patch.object(I.os,'open',new=changed):
                first=self.witness(fd)
            self.assertEqual(first.windows[0].source_end,64)
            self.assertEqual(first.members[1][2],hashlib.sha256(leaf()).hexdigest())
            with self.assertRaisesRegex(I.Refusal,'declared source window overrun'):self.witness(fd)

    def test_window_metadata_and_frozen_output_exact_minus_one(self):
        with project() as (_,fd):
            result=self.witness(fd)
            ledger=dict(result.ledger)
            self.assertEqual(ledger['metadata'],I._CAPTURE_BYTES+I._ROOT_LIVE+W._STORED+
                             I._GRAPH_BYTES+I._GRAPH_SCRATCH+W._LEAF_BYTES+I._JSON_KEY_BYTES)
            self.assertEqual(ledger['receipt'],I._RECEIPT_CORE+I._RECEIPT_CUE+3*I._RECEIPT_MEMBER+
                             W._RESULT_CORE+W._RESULT_ROW)
            self.assertEqual(self.witness(fd,test_limits={'metadata':ledger['metadata'],
                                                          'receipt':ledger['receipt']}),result)
            with patch.object(I._Json,'_scan',side_effect=AssertionError) as scan:
                with self.assertRaisesRegex(I.Refusal,'metadata budget'):
                    self.witness(fd,test_limits={'metadata':ledger['metadata']-1})
                scan.assert_not_called()
            with patch.object(I,'_make_receipt',side_effect=AssertionError) as freeze:
                with self.assertRaisesRegex(I.Refusal,'receipt budget'):
                    self.witness(fd,test_limits={'receipt':ledger['receipt']-1})
                freeze.assert_not_called()


if __name__=='__main__':unittest.main()
