"""Private G2a contracts; uses no compiler, external tools or demo link."""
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


PROFILE=(b'nwgraph 1\nprofile nw.common.d3d12.fl12_0.sm6_0.v1 '
         b'sha256:v1:d2c53aeaebb76024b3ec89f59814a00e84aaa5131e190a802ede0a956302e17a\n')
ATTR=' frequency=initialization residency=logical\n'
CLOCK=b'''{"format":"nw13.instrument-sequence","version":2,"tick_rate_hz":48000,
"duration_ticks":DURATION,
"instruments":[{"id":"tone","waveform":"sine","gain":0,"pan":0,"seed":4,
"filter":{"type":"one_pole_lowpass","cutoff_hz":8000},"envelope":
{"attack_ticks":24,"decay_ticks":0,"sustain":1,"release_ticks":48}}],
"tracks":[{"id":"clock_only","bus":"music","notes":[{"tick":0,"duration":24,
"instrument":"tone","frequency_millihz":330000,"velocity":0}]}]}'''
LEAF=(PROFILE+b'''node camera nw.camera.tracked@4.0.0 frequency=initialization residency=logical
param recipe "{\\"curve\\":[0,-0.5,1.0],\\"name\\":\\"quote # is data\\"}"
node render nw.render.raster_passes@11.0.0
param draw_groups "{\\"prototype_ids\\":[0],\\"version\\":1}"
input camera camera.out
layout render 3.14 -7
''')


def master(names, *, duration=64, offset=0):
    def node(ident,kind,body=''):
        return 'node '+ident+' nw.film.'+kind+'@1.0.0'+ATTR+body
    rows=[
        node('clock','clock','param rate 48000\nparam width 1920\nparam height 1080\n'),
        node('clip_begin','clip_begin'),node('title_begin','title_begin')]
    prev='clip_begin'
    for i,name in enumerate(names):
        ident='clip_%d'%i
        rows.append(node(ident,'clip','param label "%d # cue"\nparam production "%s"\n'
                          'param duration %d\nparam local_start %d\ninput previous %s.out\n'
                          %(i,name,duration,offset,prev)))
        prev=ident
    rows.extend((node('score','score','param source "clock.song.json"\nparam sha256 "'+'a'*64+'"\n'),
                 node('compose','compose','input clock clock.out\ninput clips '+prev+
                      '.out\ninput titles title_begin.out\ninput score score.out\n')))
    return PROFILE+''.join(rows).encode()


@contextmanager
def tree(names=('unit-a.nwgraph',), *, root=None, leaf=LEAF, score=None, ticks=64):
    with tempfile.TemporaryDirectory() as td:
        folder=Path(td)
        (folder/'root.nwgraph').write_bytes(master(names) if root is None else root)
        for name in set(names):
            if name!='root.nwgraph':
                (folder/name).write_bytes(leaf)
        (folder/'clock.song.json').write_bytes(CLOCK.replace(b'DURATION',str(ticks*len(names)).encode())
                                               if score is None else score)
        fd=os.open(folder,os.O_DIRECTORY|os.O_CLOEXEC)
        try:
            yield folder,fd
        finally:
            os.close(fd)


@unittest.skipUnless(hasattr(os,'O_PATH') and Path('/proc/self/fd').is_dir(),'Linux pinned local read')
class Ingress(unittest.TestCase):
    def census(self,fd,**kw):
        return I.census(fd,b'root.nwgraph',**kw)

    def test_role_order_only_lexical_and_no_file_writes(self):
        names=('new-a.nwgraph','new-b.nwgraph','new-a.nwgraph')
        with tree(names) as (folder,fd):
            before=sorted((p.name,p.read_bytes()) for p in folder.iterdir())
            receipt=self.census(fd)
            self.assertEqual(receipt.status,'source-window-pending')
            self.assertEqual([x.name for x in receipt.cues],[n.encode() for n in names])
            self.assertEqual([x.start for x in receipt.cues],[0,64,128])
            self.assertEqual([x[0] for x in receipt.members],
                             [b'root.nwgraph',b'new-a.nwgraph',b'new-b.nwgraph',b'clock.song.json'])
            self.assertTrue(all(type(d) is str and len(d)==64 for _,_,d,_ in receipt.members))
            self.assertEqual(receipt.declared_score_sha256,'a'*64)
            self.assertEqual(receipt.timeline_end,192)
            self.assertEqual(before,sorted((p.name,p.read_bytes()) for p in folder.iterdir()))
            self.assertFalse(any('nw03_compiler' in n or 'nodewerkc' in n for n in sys.modules))

    def test_crlf_and_lexical_quote_comment_controls(self):
        root=master(('unit-a.nwgraph',)).replace(b'0 # cue',b'0 \\" # cue').replace(b'\n',b'\r\n')
        leaf=LEAF.replace(b'\n',b'\r\n')
        with tree(root=root,leaf=leaf) as (_,fd):
            self.assertIn(b'" #',self.census(fd).cues[0].label)
        for bad in (LEAF+b'# hidden\vcontrol\n',
                    LEAF.rstrip(b'\n')+b'\r',
                    LEAF.replace(b'quote #',b'quote\\x23'),
                    LEAF.replace(b'quote # is data','quoé'.encode()),
                    LEAF.replace(b'param draw_groups',b'param unknown_json'),
                    LEAF.replace(b'camera.out',b'absent.out'),
                    LEAF.replace(b'camera.out',b'render.out'),
                    LEAF.replace(b'frequency=initialization',b'frequency=frame frequency=initialization')):
            with self.subTest(bad=bad[:25]),tree(leaf=bad) as (_,fd):
                with self.assertRaises(I.Refusal):self.census(fd)

    def test_root_has_exact_peer_authority_before_peer_open(self):
        root=master(('unit-a.nwgraph',))
        cases=(root.replace(b'nw.film.clip@1.0.0',b'nw.film.clip@2.0.0'),
               root.replace(b'param duration 64',b'param extra "secret.nwgraph"\nparam duration 64'),
               root+b'input extra clock.out\n',
               root.replace(b'input previous clip_begin.out',b'input previous clip_0.out'),
               root.replace(b'out\n',b'wrong\n',1),
               root.replace(b'unit-a.nwgraph',b'root.nwgraph'),
               root.replace(b'unit-a.nwgraph',b'../../absent.nwgraph'),
               root.replace(b'param duration 64',b'param duration 4294967295'),
               root.replace(b'param local_start 0',b'param local_start 4294967290'))
        for data in cases:
            with tree(root=data) as (_,fd):
                original=os.open; names=[]
                def probe(path,*a,**kw):
                    if type(path) is bytes:names.append(path)
                    return original(path,*a,**kw)
                with patch.object(I.os,'open',new=probe):
                    with self.assertRaises(I.Refusal):self.census(fd)
                self.assertEqual(names,[b'root.nwgraph'])

    def test_global_clock_and_no_semantic_source_window_assertion(self):
        for duration in (64,65):
            root=master(('unit-a.nwgraph',),duration=duration,offset=9)
            with tree(root=root,ticks=duration) as (_,fd):
                cue=self.census(fd).cues[0]
                self.assertEqual((cue.local_start,cue.local_end),(9,9+duration))
                # Test-only independently known source end; never accepted as
                # an ingress argument or used to forge a G1-ready receipt.
                self.assertEqual(cue.local_start<=73 and cue.local_end-cue.local_start<=73-cue.local_start,
                                 duration==64)
                self.assertEqual(self.census(fd).status,'source-window-pending')
        with tree(root=master(('unit-a.nwgraph','unit-b.nwgraph'),duration=I.END_MAX),
                  names=('unit-a.nwgraph','unit-b.nwgraph')) as (_,fd):
            with self.assertRaisesRegex(I.Refusal,'global clock'):self.census(fd)

    def test_clock_preunmarshal_limits_and_duplicate(self):
        raw=CLOCK.replace(b'DURATION',b'64')
        for nonclock in (raw.replace(b'"gain":0',b'"gain":0,"gain":0'),
                         raw.replace(b'"instruments":[',b'"instruments":'+b'['*9),
                         raw.replace(b'"duration_ticks":64',b'"duration_ticks":'+b'6'*17),
                         raw+b' '*(4097-len(raw))):
            with tree(score=nonclock) as (_,fd),patch.object(I.json,'loads',side_effect=AssertionError):
                with self.assertRaises(I.Refusal):self.census(fd)
        exact=raw+b' '*(4096-len(raw))
        with tree(score=exact) as (_,fd):
            self.assertEqual(self.census(fd).members[-1][1],4096)
            with self.assertRaisesRegex(I.Refusal,'member budget'):
                self.census(fd,test_limits={'clock':4095})
        for bad in (raw.replace(b'"gain":0',b'"gain":-0'),
                    raw.replace(b'"gain":0',b'"gain":true'),
                    raw.replace(b'"duration_ticks":64',b'"duration_ticks":65'),
                    raw.replace(b'"velocity":0',b'"velocity":1')):
            with tree(score=bad) as (_,fd):
                with self.assertRaises(I.Refusal):self.census(fd)

    def test_census_storage_and_visits_exact_one_below(self):
        with tree() as (_,fd):
            receipt=self.census(fd)
            caps=dict(receipt.ledger)
            self.assertNotEqual(caps['json_spans'],caps['visits'])
            self.assertEqual(self.census(fd,test_limits=caps),receipt)
            for k,v in caps.items():
                with self.subTest(k=k):
                    with self.assertRaisesRegex(I.Refusal,k+' budget'):
                        self.census(fd,test_limits={k:v-1})
            leafline=max(map(len,LEAF.split(b'\n')))
            longest=max(leafline,max(map(len,master(('unit-a.nwgraph',)).split(b'\n'))))
            self.assertEqual(self.census(fd,test_limits={'line':longest}),receipt)
            with self.assertRaisesRegex(I.Refusal,'physical line'):
                self.census(fd,test_limits={'line':longest-1})

    def test_fd_owner_symlinks_hardlinks_fifos_do_not_activate(self):
        for kind in ('symlink','hardlink','fifo'):
            with tree() as (folder,fd):
                target=folder/'unit-a.nwgraph';target.unlink()
                source=folder/'target.nwgraph';source.write_bytes(LEAF)
                if kind=='symlink':target.symlink_to(source)
                elif kind=='hardlink':os.link(source,target)
                else:os.mkfifo(target)
                original=os.open
                reads=[]
                def probe(path,flags,*a,**kw):
                    if flags & os.O_NONBLOCK:reads.append(path)
                    return original(path,flags,*a,**kw)
                with patch.object(I.os,'open',new=probe):
                    with self.assertRaisesRegex(I.Refusal,'not singly linked'):self.census(fd)
                self.assertEqual(len(reads),1)  # root read, no device/FIFO read
                os.fstat(fd)

    def test_same_fd_not_path_reopen_and_detect_flap(self):
        with tree() as (folder,fd):
            original=os.open
            old=folder/'unit-a.nwgraph'
            def swapped(path,flags,*a,**kw):
                new=original(path,flags,*a,**kw)
                if path==b'unit-a.nwgraph':
                    old.rename(folder/'old.nwgraph')
                    old.write_bytes(b'bad replacement')
                return new
            with patch.object(I.os,'open',new=swapped):
                receipt=self.census(fd)
            self.assertEqual(receipt.members[1][2],hashlib.sha256(LEAF).hexdigest())
            self.assertEqual(old.read_bytes(),b'bad replacement')
        with tree() as (_,fd):
            real=os.read
            def short(r,n):return real(r,n-1)
            with patch.object(I.os,'read',new=short):
                with self.assertRaisesRegex(I.Refusal,'unstable member'):self.census(fd)
            os.fstat(fd)

    def test_capture_never_adopts_renamed_peer_as_a_second_owner(self):
        names=('new-a.nwgraph','new-b.nwgraph')
        with tree(names) as (folder,fd):
            original=os.open
            def alias(path,flags,*a,**kw):
                if path==b'new-b.nwgraph':
                    (folder/'new-a.nwgraph').rename(folder/'new-b.nwgraph')
                return original(path,flags,*a,**kw)
            with patch.object(I.os,'open',new=alias):
                with self.assertRaisesRegex(I.Refusal,'aliased peer object'):self.census(fd)
            os.fstat(fd)

    def test_embedded_json_census_refuses_before_unmarshal(self):
        prefix=PROFILE+b'node camera nw.camera.tracked@4.0.0\nparam recipe '
        def file(j):
            return prefix+json.dumps(j).encode()+b'\n'
        for data,reason in (
            ('{"a":{"k":2,"k":3}}','duplicate key'),
            ('{"a":['+'['*16+'0'+']'*16+']}','JSON depth'),
            ('{"n":1e39}','JSON exponent'),
            ('{"n":1'+('0'*32)+'}','JSON numeric extent'),
            ('{"n":[0,]}','JSON numeric syntax'),
            ('{"n":0}{}','JSON trailing content'),
            ('{"\\u006e":0}','JSON escaped key'),
        ):
            with self.subTest(data=data),tree(leaf=file(data)) as (_,fd):
                with patch.object(I.json,'loads',side_effect=AssertionError):
                    with self.assertRaisesRegex(I.Refusal,reason):self.census(fd)

    def test_packed_dense_owners_stay_in_independent_backing_budget(self):
        names=[b'n'+b'a'*59+('%04d'%i).encode() for i in range(128)]
        ports=[b'p'+b'b'*59+('%04d'%i).encode() for i in range(32)]
        leaf=bytearray(PROFILE)
        for i,ident in enumerate(names):
            leaf.extend(b'node '+ident+b' nw.camera.tracked@4.0.0\n')
            if i==0:
                obj=('{"'+'z'*128+'":')*15+'0'+'}'*15
                leaf.extend(b'param recipe '+json.dumps(obj).encode()+b'\n')
            else:
                for port in ports:
                    leaf.extend(b'input '+port+b' '+names[i-1]+b'.'+port+b'\n')
        with tree(leaf=bytes(leaf)) as (_,fd):
            receipt=self.census(fd)
            ledger=dict(receipt.ledger)
            self.assertEqual(ledger['inputs'],4064+5)
            self.assertEqual(ledger['metadata'],I._CAPTURE_BYTES+I._ROOT_LIVE+I._GRAPH_BYTES+I._GRAPH_SCRATCH+I._JSON_KEY_BYTES)
            self.assertLess(ledger['metadata'],2*1024**2)
            self.assertEqual(self.census(fd,test_limits={'metadata':ledger['metadata']}),receipt)
            original=I._Json._scan
            called=[]
            def check(lexer):
                called.append(lexer.clock)
                return original(lexer)
            with patch.object(I._Json,'_scan',new=check):
                with self.assertRaisesRegex(I.Refusal,'metadata budget'):
                    self.census(fd,test_limits={'metadata':ledger['metadata']-1})
            self.assertEqual(called,[])  # didn't construct/use key backing

    def test_packed_roster_overlaps_leaf_json_and_receipt_is_precharged(self):
        peer='p'*64+'-'+'q'*(112-65-len('.nwgraph'))+'.nwgraph'
        names=(peer,)*64
        root=master(names)
        for i in range(64):
            short=('%d # cue'%i).encode()
            long=('%02d'%i).encode()+b'X'*94
            root=root.replace(b'param label "'+short+b'"',b'param label "'+long+b'"')
        with tree(names,root=root) as (_,fd):
            r=self.census(fd)
            ledger=dict(r.ledger)
            expected=I._CAPTURE_BYTES+I._ROOT_LIVE+I._GRAPH_BYTES+I._GRAPH_SCRATCH+I._JSON_KEY_BYTES
            receipt_cap=I._RECEIPT_CORE+64*I._RECEIPT_CUE+3*I._RECEIPT_MEMBER
            self.assertEqual(len(r.cues),64)
            self.assertEqual(sum(len(x.name)+len(x.label) for x in r.cues),13312)
            self.assertEqual([x.start for x in r.cues],list(range(0,4096,64)))
            self.assertEqual(len(r.members),3)  # all leaves reuse one owner
            self.assertEqual(ledger['metadata'],expected)
            self.assertEqual(ledger['receipt'],receipt_cap)
            self.assertEqual(self.census(fd,test_limits={'metadata':expected,'receipt':receipt_cap}),r)
            with patch.object(I._Json,'_scan',side_effect=AssertionError('key arena not reserved')):
                with self.assertRaisesRegex(I.Refusal,'metadata budget'):
                    self.census(fd,test_limits={'metadata':expected-1})
            with patch.object(I,'_make_receipt',side_effect=AssertionError('freeze not reserved')) as freeze:
                with self.assertRaisesRegex(I.Refusal,'receipt budget'):
                    self.census(fd,test_limits={'receipt':receipt_cap-1})
                freeze.assert_not_called()

    def test_receipt_digest_rows_share_freeze_bound_at_full_member_count(self):
        names=tuple('leaf-%02d.nwgraph'%i for i in range(62))
        names=names+(names[0],names[-1])
        with tree(names) as (_,fd):
            total=I._RECEIPT_CORE+64*I._RECEIPT_CUE+64*I._RECEIPT_MEMBER
            r=self.census(fd,test_limits={'receipt':total})
            self.assertEqual(len(r.members),64)
            self.assertEqual(dict(r.ledger)['receipt'],total)
            self.assertEqual(r.members[1][2],hashlib.sha256(LEAF).hexdigest())
            with patch.object(I,'_make_receipt',side_effect=AssertionError) as freeze:
                with self.assertRaisesRegex(I.Refusal,'receipt budget'):
                    self.census(fd,test_limits={'receipt':total-1})
                freeze.assert_not_called()

    def test_leaf_unsupported_never_implies_semantic_readiness(self):
        leaf=PROFILE+(b'setting history anything\nnode c nw.camera.tracked@999.0.0\n'
                      b'param seed no\n')
        with tree(leaf=leaf) as (_,fd):
            r=self.census(fd)
            self.assertEqual(r.members[1][3],'leaf-lexical-unsupported')
            self.assertEqual(r.status,'source-window-pending')
        with self.assertRaisesRegex(I.Refusal,'snapshot refused'):
            I.census(1<<200,b'root.nwgraph')

    def test_traversal_debits_before_advancing_iterators(self):
        g=I._Gauge({'visits':1})
        with g.hold(I._GRAPH_BYTES):
            graph=I._Graph(g)
            graph.new(b'node',b'nw.camera.tracked@4.0.0')
            advanced=[]
            def fields(_):
                advanced.append(True)
                yield (1,b'in',b'node',b'out')
            with patch.object(graph,'fields',new=fields):
                with self.assertRaisesRegex(I.Refusal,'visits budget'):
                    graph.topology()
            self.assertEqual(advanced,[])
            self.assertEqual(g.live_metadata,I._GRAPH_BYTES)
        self.assertEqual(g.live_metadata,0)

    def test_terminal_failure_after_root_is_captured(self):
        class PrivateCancel(BaseException):
            pass
        for error,wrap in ((MemoryError,I.Refusal),(KeyboardInterrupt,KeyboardInterrupt),
                           (GeneratorExit,GeneratorExit),(PrivateCancel,I.Refusal),
                           (SystemExit,SystemExit)):
            with self.subTest(error=error),tree() as (_,fd):
                real=os.read
                calls=[]
                before=len(os.listdir('/proc/self/fd'))
                def second(r,n):
                    calls.append(n)
                    if len(calls)==2:
                        if error is SystemExit:raise SystemExit(17)
                        raise error()
                    return real(r,n)
                with patch.object(I.os,'read',new=second):
                    try:self.census(fd)
                    except wrap as exc:
                        self.assertIsNone(exc.__context__)
                        self.assertIsNone(exc.__cause__)
                        if wrap is SystemExit:self.assertEqual(exc.code,17)
                        trace=exc.__traceback__
                        while trace is not None:
                            self.assertNotIn(trace.tb_frame.f_code.co_name,('_run','_capture'))
                            trace=trace.tb_next
                    else:self.fail('expected terminal failure')
                self.assertEqual(len(calls),2)
                self.assertEqual(len(os.listdir('/proc/self/fd')),before)
                os.fstat(fd)
                self.assertEqual(self.census(fd).status,'source-window-pending')

    def test_refusals_do_not_retain_private_work_traceback(self):
        with tree() as (_,fd):
            with patch.object(I.os,'read',side_effect=KeyboardInterrupt()):
                try:self.census(fd)
                except KeyboardInterrupt as exc:
                    trace=exc.__traceback__
                    while trace is not None:
                        self.assertNotIn(trace.tb_frame.f_code.co_name,('_run','_capture'))
                        trace=trace.tb_next
                else:self.fail('expected cancellation')
            with patch.object(I.os,'read',side_effect=OSError()):
                try:self.census(fd)
                except I.Refusal as exc:
                    self.assertIsNone(exc.__context__)
                    trace=exc.__traceback__
                    while trace is not None:
                        self.assertNotIn(trace.tb_frame.f_code.co_name,('_run','_capture'))
                        trace=trace.tb_next
                else:self.fail('expected sanitized refusal')
            os.fstat(fd)


if __name__=='__main__':unittest.main()
