"""Private G1 contracts. Stock-reference test requires the pinned read-only checkout."""
import base64
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import unittest
from threading import Event, Thread
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
import nw06_catalog_cert as C

FHD=(1920,1080)
QHD=(2560,1440)
ZERO=(0,)*5


def fixture(groups=1,proto=1,per=1,instances=1,parents=0,lights=1,extent=FHD):
    """Make fully decodable, independent RPT7 tables, not opaque corpus SHAs."""
    rows=[[] for _ in range(7)]
    for p in range(proto):
        rows[0].append((p,60+2*p,61+2*p,3,3,2,0,0))
    for k in range(parents):
        rows[1].append((k,0,1,0,0,0,1,0))
    for m in range(proto*per):
        rows[3].append((m,m,300+m,m//per,m%per,0,0,1))
        rows[4].append((m,300+m,2,2,2,5,1,0))
    for l in range(lights):
        rows[5].append((l,1,1,0,0,0,0,0))
    for g in range(groups):
        p=g%proto
        scene=parents+g
        rows[1].append((scene,1+g%parents if parents else 0,1,0,100+g,instances,2 if parents else 1,0))
        rows[2].append((g,p,scene,p*per,per,len(rows[6]),per*instances,100+g))
        for ins in range(instances):
            for ordinal in range(per):
                idx=len(rows[6]);m=p*per+ordinal
                rows[6].append((idx,200+g*instances+ins,60+2*p,61+2*p,0,3,0,3,100+g,ins,1,
                                2*idx+1,2*idx+2,idx+1,300+m,g,p,m,scene,ordinal))
    off=[];data=bytearray()
    for fam,items in enumerate(rows):
        off.append(144+len(data))
        for item in items:data.extend(struct.pack('<20I' if fam==6 else '<8I',*item))
    hdr=(0x37545052,2,144+len(data),24,*(len(seq) for seq in rows),1,0,*extent,
         1024,1024,128,64,1,2,20,21,22,23,*off,16,9,0,0)
    return struct.pack('<36I',*hdr)+bytes(data)


def sections(n):
    return (3,1,2,5,n,max(2,n+1))


def start(parts,roles,**kw):
    s=C.Session(**kw)
    s.open(1,roles,1,sections(roles))
    s.add_raster(b'graph',FHD,parts,24)
    return s


def finish(s,n,which=0):
    s.begin(which)
    for _ in range(n):
        token=s.claim()
        if s.emit(token) is not None:raise AssertionError('escaped output')
    s.seal()


def stock_oracle(tables):
    # Check all three directly consumed implementation blobs before imports.
    # Run only in a trusted, read-only checkout (other imports are not authenticated here).
    oracle="""
import sys,hashlib,struct,base64,json
from pathlib import Path
tools=Path(sys.argv[1]).resolve()/'tools'
for name,sha in (('nw06_raster_hierarchy_program','2c354b8bcb02b43a59537422184249428bbe3530'),
                 ('nw06_raster_shaders','2c428ef8e5473108c8e7a357ee038bc259906802'),
                 ('nwp_raster_hierarchy','faea27a8965697dbefcddbb71a499bf5cb82477e')):
    data=(tools/(name+'.py')).read_bytes()
    if hashlib.sha1(b'blob '+str(len(data)).encode()+b'\\0'+data).hexdigest()!=sha:
        raise ValueError('stock oracle blob mismatch: '+name)
sys.path.insert(0,str(tools))
import nwp_package,nw06_raster_hierarchy_program as stock,nwp_raster_hierarchy as wire
out=[]
for raw in json.load(sys.stdin):
    t=wire.decode(base64.b64decode(raw,validate=True))
    out.append([stock._arguments(t.header[31],g[5]+i).encode().hex()
                for g in t.groups for i in range(0,g[6],g[4])])
print(json.dumps(out))
"""
    p=subprocess.run([sys.executable,'-I','-B','-c',oracle,os.environ.get('NW_CAT_STOCK',str(ROOT))],
                     text=True,input=json.dumps([base64.b64encode(t).decode() for t in tables]),
                     capture_output=True,check=False,timeout=30)
    if p.returncode:raise AssertionError(p.stderr)
    return [tuple(bytes.fromhex(x) for x in role) for role in json.loads(p.stdout)]


class Certificate(unittest.TestCase):
    def assert_rejected(self,s,f,*a):
        with self.assertRaises(C.Refusal):f(*a)
        self.assertEqual((s.state,s.usage),('ABORTED',ZERO))

    def test_compare_stock_complete(self):
        tables=[fixture(),fixture(groups=2,proto=2,per=2,instances=3),
                fixture(groups=8,proto=4,per=2,instances=4,parents=4,lights=4)]
        self.assertEqual(len(tables[-1]),6672)
        references=stock_oracle(tables)
        for t,ref in zip(tables,references):
            s=start(t,len(ref));finish(s,len(ref));self.assertEqual(s.commit(sections(len(ref))),ref)
        with patch.object(C,'_PREFIX',b'!'+C._PREFIX[1:]):
            s=start(tables[0],1);finish(s,1);self.assertNotEqual(s.commit(sections(1)),references[0])
        self.assertIn(b'Parts[89u]',references[0][0])
        self.assertIn(b'Parts[1633u]',references[-1][-1])

    def test_budget_exact_and_one_short(self):
        t=fixture(per=2,instances=3)
        s=start(t,3);finish(s,3);orig=s.commit(sections(3))
        sizes=list(map(len,orig));peak=max(sizes)
        limits=dict(role_limit=peak,bank_limit=sum(sizes),retained_limit=sum(sizes),
                    live_limit=2*peak,raw_limit=len(t)+5,meta_limit=C._metadata_size(1,3,1)+24)
        s=start(t,3,**limits);finish(s,3);self.assertEqual(s.commit(sections(3)),orig)
        for k in limits:
            with self.subTest(cap=k):
                low=dict(limits);low[k]-=1
                s=C.Session(**low);s.open(1,3,1,sections(3))
                self.assert_rejected(s,s.add_raster,b'graph',FHD,t,24)

    def test_three_bank_occurrences(self):
        a,b=fixture(),fixture(extent=QHD);s=C.Session();s.open(2,2,3,sections(2))
        self.assertEqual([s.add_raster(b'g',FHD,a,24),s.add_raster(b'g',QHD,b,24),
                          s.add_raster(b'g',FHD,a,24)],[0,1,0])
        self.assertEqual(s.usage[0],len(a)+len(b)+2)
        self.assertFalse(C.repeated_bank('sdf',b'g',FHD,b'g',FHD))
        finish(s,1,0);finish(s,1,1);self.assertEqual(len(s.commit(sections(2))),2)
        self.assertEqual((s.state,s.usage),('COMMITTED',ZERO))
        with self.assertRaises(C.Refusal):s.commit(sections(2))
        self.assertEqual(s.state,'COMMITTED')

    def test_structural_errors_and_immutable_identity(self):
        t=fixture(per=2,instances=2);h=struct.unpack_from('<36I',t)
        for at,val in ((31*4,h[31]+2),(2*4,len(t)+4),(h[27]+5*4,4),
                       (h[31]+9*4,4),(h[31]+80+4,999),(h[31]+160+4,200),
                       (h[28]+3*4,3),(h[31]+17*4,1),(h[31]+5*4,12)):
            m=bytearray(t);struct.pack_into('<I',m,at,val)
            s=C.Session();s.open(1,2,1,sections(2))
            self.assert_rejected(s,s.add_raster,b'g',FHD,bytes(m),24)
        for e,o,raw in ((QHD,24,t),(FHD,25,t),(FHD,24,bytearray(t))):
            s=C.Session();s.open(1,2,1,sections(2));self.assert_rejected(s,s.add_raster,b'g',e,raw,o)
        s=C.Session();s.open(1,2,2,sections(2));s.add_raster(b'g',FHD,t,24)
        self.assert_rejected(s,s.add_raster,b'g',FHD,fixture(instances=2),24)

    def test_duplicate_group_leaf_banks_and_occurrence_fram(self):
        tables=fixture(groups=2)
        h=struct.unpack_from('<36I',tables)
        # Reused leaf must fail even before the bank lookup; separately reject
        # two different (internally consistent) scene leaves sharing one bank.
        for changes in (((h[27]+32+2*4,0),(h[31]+80+18*4,0)),
                        ((h[26]+32+4*4,100),(h[27]+32+7*4,100),(h[31]+80+8*4,100)),
                        ((h[27]+32+2*4,0),(h[27]+32+7*4,100),
                         (h[31]+80+8*4,100),(h[31]+80+18*4,0))):
            b=bytearray(tables);s=C.Session();s.open(1,2,1,sections(2))
            for at,val in changes:struct.pack_into('<I',b,at,val)
            with self.assertRaisesRegex(C.Refusal,'shared group leaf or bank owner'):
                s.add_raster(b'g',FHD,bytes(b),24)
            self.assertEqual((s.state,s.usage),('ABORTED',ZERO))
        b=bytearray(tables);struct.pack_into('<I',b,h[31]+10*4,0)
        s=C.Session();s.open(1,2,1,sections(2));self.assert_rejected(s,s.add_raster,b'g',FHD,bytes(b),24)
        s=C.Session();self.assert_rejected(s,s.open,2,2,3,(3,1,2,5,2,2))

    def test_metadata_exhaustion_and_unknown_term_limit(self):
        s=C.Session(meta_limit=65536);self.assert_rejected(s,s.open,1,1000,1,sections(1000))
        self.assertEqual(C._tape_bytes(65536,524288),524288)
        for terms,capacity in ((65537,999999),(65536,524287),(-1,65536)):
            with self.assertRaises(C.Refusal):C._tape_bytes(terms,capacity)
        for args in ((129,129,129),(1,4097,1),(1,1,4097)):
            s=C.Session();self.assert_rejected(s,s.open,*args,sections(args[1]))

    def test_late_abort_and_no_retry(self):
        t=fixture()
        for bad in ((3,1,2,5,1,4097),(3,1,2,5,1,3)):
            s=start(t,1);finish(s,1);self.assertGreater(s.usage[2],0)
            self.assert_rejected(s,s.commit,bad)
            self.assert_rejected(s,s.commit,sections(1));self.assert_rejected(s,s.open,1,1,1,sections(1))
        n=start(t,1);finish(n,1);self.assertTrue(n.commit(sections(1)))

    def test_stale_foreign_double_claim_double_redeem(self):
        t=fixture();s=start(t,1);s.begin(0);first=s.claim();s.abort()
        n=start(t,1);n.begin(0);n.claim();self.assert_rejected(n,n.emit,first)
        n=start(t,1);n.begin(0);n.claim();self.assert_rejected(n,n.claim)
        n=start(t,1);n.begin(0);a=n.claim()
        self.assertIsNone(n.emit(a));self.assert_rejected(n,n.emit,a)
        n=start(t,1);n.begin(0);self.assert_rejected(n,n.begin,0)
        n=start(t,1);self.assert_rejected(n,n.commit,sections(1))
        s=C.Session();self.assert_rejected(s,s.begin,0)

    def test_late_source_identity_is_checked(self):
        n=start(fixture(),1);finish(n,1)
        n._out[0]=b'!'+n._out[0][1:]  # simulate internal custody failure
        self.assert_rejected(n,n.commit,sections(1))

    def test_foreign_abort_and_reentrant_abort_do_not_discard_owner(self):
        paused=Event();release=Event();state={};original=C._uint_width
        def owner():
            try:
                s=start(fixture(),1);s.begin(0);tok=s.claim()
                state.update(session=s,token=tok)
                def during_emit(word):
                    self.assertGreater(s.usage[-1],0)
                    with self.assertRaisesRegex(C.Refusal,'nested'):s.abort()
                    paused.set()
                    if not release.wait(5):raise AssertionError('watchdog timed out')
                    return original(word)
                with patch.object(C,'_uint_width',new=during_emit):s.emit(tok)
                s.seal()
                state['result']=s.commit(sections(1))
                state['terminal']=(s.state,s.usage)
            except BaseException as e:
                state['error']=e;paused.set()
        worker=Thread(target=owner);worker.start()
        try:
            self.assertTrue(paused.wait(5));self.assertNotIn('error',state)
            s=state['session']
            calls=((s.abort,()),(s.emit,(state['token'],)),(s.begin,(0,)),(s.claim,()),
                   (s.seal,()),(s.commit,(sections(1),)),(s.open,(1,1,1,sections(1))),
                   (s.add_raster,(b'g',FHD,fixture(),24)))
            for f,args in calls:
                with self.assertRaisesRegex(C.Refusal,'foreign session worker'):f(*args)
        finally:
            release.set();worker.join(5)
        self.assertFalse(worker.is_alive());self.assertNotIn('error',state)
        self.assertEqual(state['terminal'],('COMMITTED',ZERO))
        self.assertEqual(len(state['result']),1)

    def test_cancel_does_not_export_working_emitter_frame(self):
        class PrivateCancel(BaseException): pass

        for throw,out in ((KeyboardInterrupt(),KeyboardInterrupt),(GeneratorExit(),GeneratorExit),
                          (SystemExit(17),SystemExit),(PrivateCancel(),C.Refusal)):
            s=start(fixture(),1);s.begin(0);tok=s.claim()
            # Raise a fresh exception; no test-side reference retains its traceback.
            def trip(_):
                if type(throw) is SystemExit: raise SystemExit(throw.code)
                raise type(throw)()
            with patch.object(C,'_uint_width',new=trip):
                try:s.emit(tok)
                except out as exc:
                    self.assertIsNone(exc.__context__)
                    self.assertIsNone(exc.__cause__)
                    if out is SystemExit:self.assertEqual(exc.code,17)
                    trace=exc.__traceback__
                    while trace is not None:
                        self.assertNotEqual(trace.tb_frame.f_code.co_name,'emit')
                        trace=trace.tb_next
                else:self.fail('expected interruption')
            self.assertEqual((s.state,s.usage,s._out,s._token),('ABORTED',ZERO,None,None))

    def test_failure_after_debit_and_generation_exhaustion(self):
        t=fixture();n=start(t,1);n.begin(0);tok=n.claim()
        with patch.object(C,'_uint_width',side_effect=ArithmeticError('injected')):
            with self.assertRaises(C.Refusal) as err:n.emit(tok)
            self.assertIsNone(err.exception.__context__)
        self.assertEqual((n.state,n.usage,n._out,n._token),('ABORTED',ZERO,None,None))
        with patch.object(C,'_NEXT',C.MAX_GENERATION-1):
            last=C.Session()
            with self.assertRaises(C.Refusal):C.Session()
            self.assertEqual((last.state,C._NEXT),('NEW',C.MAX_GENERATION))


if __name__=='__main__':unittest.main()
