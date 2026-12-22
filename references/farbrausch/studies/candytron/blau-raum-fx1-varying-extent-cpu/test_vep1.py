"""Small strict/lifetime tests plus one real-size synthetic author-derived chain."""
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import unittest
from traceback import walk_tb
from weakref import ref
from unittest.mock import patch

import vep1 as v

HERE=Path(__file__).resolve().parent
PROOF='ffc4888818224de6d58f94b1f8190533dabd77f69e1b88c69f9a1181759606bc'
def receipt_plan(payload):
    if sha256(payload).hexdigest()!=PROOF:raise ValueError('wrong source receipt')
    rows=json.loads(payload)['rows']
    extents=sorted({tuple(row['write']) for row in rows[:-1]})
    stores=[]
    for row in rows[:-1]:
        p=extents.index(tuple(row['write']))
        gain=row['gain']
        op=row['op']
        if op=='subtract-color':stores.append(dict(op='subtract_q8',pool=p,gain=4*gain,rgb8=row['rgb']))
        elif op=='square-q5':stores.append(dict(op='twopair_q5',pool=p,gain=gain,offset_q5=row['offsets_q5']))
        else:
            assert op in ('quarter-horizontal','quarter-vertical')
            vals=[[8*u,0] if op.endswith('horizontal') else [0,8*u] for u in row['offsets_q2']]
            stores.append(dict(op='twopair_q5',pool=p,gain=gain,offset_q5=vals))
    return v.read(json.dumps(dict(profile=v.PROFILE,pools=extents,stores=stores,merge='smooth')).encode())

def identity_raw():
    return dict(profile=v.PROFILE,pools=[[2,2],[4,4]],stores=[
        dict(op='subtract_q8',pool=0,gain=0,rgb8=[0,0,0]),
        dict(op='twopair_q5',pool=1,gain=64,offset_q5=[[0,0]]*4),
        dict(op='subtract_q8',pool=0,gain=255,rgb8=[0,0,0])],merge='smooth')

def constant():
    # Alpha intentionally not opaque; root alpha cannot enter output.
    return bytes((64,96,128,17))*1024**2

class Reusable(unittest.TestCase):
    def test_exact_input_domain(self):
        for mutation,expect in (
            (lambda d:d.update(profile='legacy-rpt7-v7'),'profile'),
            (lambda d:d.update(pools=[[4,4],[2,2]]),'ordered'),
            (lambda d:d.update(pools=[[2,2],[4,3]]),'axes'),
            (lambda d:d.update(pools=[[2,2],[1024,512]]),'axes'),
            (lambda d:d['stores'][1].update(offset_q5=[[4097,0]]*4),'tap operands'),
            (lambda d:d['stores'][1].update(gain=256),'tap operands'),
            (lambda d:d['stores'][0].update(gain=True),'subtract operands'),
            (lambda d:d['stores'][0].update(gain=0.0),'numeric token'),
            (lambda d:d['stores'][1].update(source='foreign'),'exact object'),
            (lambda d:d['stores'][1].update(pool=0),'live pools'),
            (lambda d:d['stores'][1].update(op='custom shader'),'unsupported CPU operation'),
            (lambda d:d.update(merge='prequantized'),'merge'),
        ):
            d=identity_raw();mutation(d)
            with self.subTest(d=d),self.assertRaisesRegex(ValueError,expect):
                v.read(json.dumps(d).encode())
        for data,expect in ((b'{"merge":"add","merge":"smooth"}','duplicate field'),
                            (b'['*200+b']'*200,'nesting'),(b'{}'+b' '*8192,'byte bound'),
                            (b'{"gain":1111111111}','overlong integer')):
            with self.subTest(data=data[:40]),self.assertRaisesRegex(ValueError,expect):
                v.read(data)

    def test_zero_branch_legacy_equation_and_contexts(self):
        # Constant input is unaffected by lattice/filter. This compares the
        # exact old stock smooth merge with B=0; it does not run stock code.
        for mode in ('smooth','add'):
            d=identity_raw();d['merge']=mode
            r=v.read(json.dumps(d).encode());p=v.plan(r,('cue/7',3,2))
            f=v.execute(p,constant());g=v.execute(v.plan(r,('cue/8',4,2)),constant())
            self.assertNotEqual(v.inspect(f,p.scope).scope,v.inspect(g,('cue/8',4,2)).scope)
            self.assertEqual(v.inspect(f,p.scope).extent,(2,2))
            self.assertEqual(v.presentation(g,('cue/8',4,2),(16,9),(4,3),(8,4)),(64,96,128,255))
            self.assertEqual(v.presentation(f,p.scope,(16,9),(4,3),(8,4)),(64,96,128,255))
            self.assertEqual(v.presentation(f,p.scope,(16,9),(4,3),(0,4)),(0,0,0,255))
            late=(('add',(0,0,65536,65536),(10,0,5)),('multiply',(0,0,65536,65536),(255,255,255)))
            self.assertEqual(v.presentation(f,p.scope,(16,9),(4,3),(8,4),late),(74,96,133,255))
            with self.assertRaisesRegex(ValueError,'layer order'):
                v.presentation(f,p.scope,(16,9),(4,3),(8,4),late[::-1])
            with self.assertRaisesRegex(ValueError,'denominator'):
                v.presentation(f,p.scope,(8191,8191),(1,1),(8,4))
            v.release(f,p.scope)
            v.release(g,('cue/8',4,2))

    def test_ledger_stale_or_partial(self):
        p=v.plan(v.read(json.dumps(identity_raw()).encode()),('cue/7',8,1))
        a,b,c=p.dispatches
        ledger=v.Ledger(p)
        with self.assertRaisesRegex(ValueError,'wrong dispatch'):
            ledger.begin(b)
        ledger.begin(a)
        with self.assertRaisesRegex(ValueError,'incomplete producer'):
            ledger.complete(a,3)
        with self.assertRaisesRegex(ValueError,'incomplete chain'):
            ledger.finalize(*p.terminal)
        ledger.complete(a,4)
        ledger.begin(b)
        ledger.complete(b,16)
        with self.assertRaisesRegex(ValueError,'wrong dispatch'):
            ledger.begin(replace(c,source=a.output))
        with self.assertRaisesRegex(ValueError,'wrong dispatch'):
            ledger.begin(replace(c,output=replace(c.output,slot=b.output.slot)))
        ledger.begin(c)
        ledger.complete(c,4)
        with self.assertRaisesRegex(ValueError,'wrong terminal'):
            ledger.finalize(p.terminal[0],a.output)
        ledger.finalize(*p.terminal)
        with self.assertRaisesRegex(ValueError,'wrong terminal'):
            ledger.finalize(*p.terminal)
        with self.assertRaisesRegex(ValueError,'derived plan'):
            v.Ledger(replace(p,terminal=(p.terminal[0],a.output)))

    def test_failed_execution_does_not_publish_a_prefix(self):
        p=v.plan(v.read(json.dumps(identity_raw()).encode()),('cue/7',8,1))
        actual=v.run_stage
        called=[]
        def interrupted(*args):
            called.append(args[-1])
            if len(called)==2:raise ValueError('injected CPU interruption')
            return actual(*args)
        with patch.object(v,'run_stage',interrupted),self.assertRaisesRegex(v.ExecutionError,'transaction failed'):
            v.execute(p,constant())
        self.assertEqual(len(called),2)
        complete=v.execute(p,constant())
        self.assertEqual(v.inspect(complete,p.scope).transitions[-1],('terminal_readable',-1,2))
        v.release(complete,p.scope)

    def test_traceback_scrub_and_control_signals_after_real_allocation(self):
        p=v.plan(v.read(json.dumps(identity_raw()).encode()),('cue/fault',8,1))
        root=constant()
        original_stage=v.run_stage
        for location in ('stage','freeze'):
            for exception in (MemoryError,KeyboardInterrupt,SystemExit):
                with self.subTest(location=location,exception=exception):
                    old=[]
                    reached=[]
                    def fail():
                        try:
                            raise ValueError('private marker never forwarded')
                        except ValueError as inner:
                            err=exception(17 if exception is SystemExit else 'private CPU exception')
                            old.append(err)
                            raise err from inner
                    def interrupted_stage(source,inp,output,out,op):
                        if len(output)==64:
                            reached.append((len(source),len(output),source[3]))
                            fail()
                        return original_stage(source,inp,output,out,op)
                    def interrupted_freeze(active):
                        reached.append((len(active),active[3]))
                        fail()
                    fn=interrupted_stage if location=='stage' else interrupted_freeze
                    with patch.object(v,'run_stage' if location=='stage' else '_freeze',fn):
                        try:
                            v.execute(p,root)
                        except exception as outward:
                            self.assertIsNot(old[0],outward)
                            self.assertIsNone(outward.__cause__)
                            self.assertIsNone(outward.__context__)
                            if exception is SystemExit:self.assertEqual(outward.code,17)
                            else:self.assertEqual(outward.args,())
                            names=[f.f_code.co_name for f,_ in walk_tb(outward.__traceback__)]
                            self.assertIn('execute',names)
                            self.assertNotIn('_execute_owned',names)
                            self.assertNotIn('interrupted_freeze',names)
                            self.assertNotIn('interrupted_stage',names)
                        else:self.fail('fault unexpectedly returned a snapshot')
                    self.assertEqual(reached,[(16,64,255)] if location=='stage' else [(16,255)])
                    # The original failure is deliberately retained by the
                    # injector. Its executed frames still cannot hold the arena.
                    for frame,_ in walk_tb(old[0].__traceback__):
                        if frame.f_code.co_name in ('_execute_owned','interrupted_freeze','interrupted_stage'):
                            self.assertFalse(any(isinstance(val,bytearray) for val in frame.f_locals.values()))
                            self.assertFalse(frame.f_locals.get('private'))
                    good=v.execute(p,root)
                    self.assertEqual(v.inspect(good,p.scope).terminal_generation,2)
                    v.release(good,p.scope)

    def test_opaque_issuer_rejects_foreign_stale_and_replaced_result(self):
        r=v.read(json.dumps(identity_raw()).encode())
        a=v.plan(r,('cue/A',10,1));b=v.plan(r,('cue/B',10,1))
        root=constant()
        t=v.execute(a,root);other=v.execute(b,root)
        self.assertRaisesRegex(ValueError,'unissued',v.presentation,v.Final(),a.scope,(16,9),(4,3),(8,4))
        self.assertRaisesRegex(ValueError,'wrong scope',v.presentation,other,a.scope,(16,9),(4,3),(8,4))
        self.assertRaisesRegex(ValueError,'wrong scope',v.release,t,b.scope)
        with self.assertRaises(TypeError):replace(t,branch=bytes(16))
        with self.assertRaises(AttributeError):t.branch=bytes(16)
        with self.assertRaisesRegex(ValueError,'already owns'):v.execute(a,root)
        v.release(t,a.scope)
        with self.assertRaisesRegex(ValueError,'unissued'):v.inspect(t,a.scope)
        new=v.execute(a,root)
        self.assertIsNot(t,new)
        self.assertRaisesRegex(ValueError,'unissued',v.presentation,t,a.scope,(16,9),(4,3),(8,4))
        self.assertEqual(v.presentation(new,a.scope,(16,9),(4,3),(8,4)),(64,96,128,255))
        weak=ref(other)
        del other
        self.assertIsNone(weak())
        again=v.execute(b,root)
        v.release(again,b.scope)
        v.release(new,a.scope)

    def test_claim_blocks_actual_nested_same_scope(self):
        p=v.plan(v.read(json.dumps(identity_raw()).encode()),('cue/busy',8,3))
        original=v.run_stage
        observed=[]
        def reenter(*args):
            if not observed:
                self.assertEqual(len(args[2]),16)
                with self.assertRaisesRegex(ValueError,'already owns'):
                    v.execute(p,constant())
                observed.append(True)
            return original(*args)
        with patch.object(v,'run_stage',reenter):
            t=v.execute(p,constant())
        self.assertEqual(observed,[True])
        self.assertEqual(v.inspect(t,p.scope).terminal_generation,2)
        v.release(t,p.scope)

    def test_no_outer_handler_or_presentation_snapshot_in_traceback(self):
        p=v.plan(v.read(json.dumps(identity_raw()).encode()),('cue/outer',8,3))
        def f(_):
            raise MemoryError('private freeze text')
        try:
            raise RuntimeError('unrelated caller handler')
        except RuntimeError:
            with patch.object(v,'_freeze',f):
                try:v.execute(p,constant())
                except MemoryError as error:
                    self.assertIsNone(error.__context__)
                    self.assertIsNone(error.__cause__)
                else:self.fail('injected OOM not observed')
        t=v.execute(p,constant())
        try:
            v.presentation(t,p.scope,(8191,8191),(1,1),(8,4))
        except ValueError as error:
            self.assertEqual(error.args,('terminal reduced denominator',))
            self.assertIsNone(error.__cause__)
            names=[frame.f_code.co_name for frame,_ in walk_tb(error.__traceback__)]
            self.assertNotIn('_present_snapshot',names)
            self.assertFalse(any(isinstance(val,v._Snapshot)
                                 for frame,_ in walk_tb(error.__traceback__)
                                 for val in frame.f_locals.values()))
        else:self.fail('invalid reduced denominator admitted')
        v.release(t,p.scope)

    def test_reject_enum_like_objects_before_any_comparison(self):
        class NonString:
            def __eq__(self, _):self.touched=True;raise AssertionError('comparison hook invoked')
            def __init__(self):self.touched=False
        r=v.read(json.dumps(identity_raw()).encode())
        p=v.plan(r,('cue/guard',19,2));kind=NonString()
        with self.assertRaisesRegex(ValueError,'merge'):
            v.plan(replace(r,merge=kind))
        with self.assertRaisesRegex(ValueError,'store operands'):
            v.plan(replace(r,stores=(replace(r.stores[0],op=kind),*r.stores[1:])))
        with self.assertRaisesRegex(ValueError,'derived plan'):
            v.execute(replace(p,dispatches=(replace(p.dispatches[0],source=kind),*p.dispatches[1:])),constant())
        t=v.execute(p,constant())
        with self.assertRaisesRegex(ValueError,'layer operands'):
            v.presentation(t,p.scope,(16,9),(4,3),(8,4),((kind,(0,0,65536,65536),(0,0,0)),))
        self.assertFalse(kind.touched)
        self.assertEqual(v.presentation(t,p.scope,(16,9),(4,3),(8,4)),(64,96,128,255))
        v.release(t,p.scope)

    def test_interruption_after_real_reservation_and_issuance(self):
        p=v.plan(v.read(json.dumps(identity_raw()).encode()),('cue/boundary',8,3))
        root=constant()
        reserve,issue=v._reserve,v._issue
        def at_reserved(claim):
            reserve(claim)
            raise KeyboardInterrupt('after reserve')
        with patch.object(v,'_reserve',at_reserved),self.assertRaises(KeyboardInterrupt):
            v.execute(p,root)
        # Registry was actually reserved before the exception; the same
        # scope must now be reservable, never cleaned via unrelated epoch.
        t=v.execute(p,root)
        v.release(t,p.scope)
        unpublished=[]
        def at_issued(claim,snapshot):
            unpublished.append(issue(claim,snapshot))
            raise KeyboardInterrupt('after issuance, before return')
        with patch.object(v,'_issue',at_issued),self.assertRaises(KeyboardInterrupt):
            v.execute(p,root)
        self.assertEqual(len(unpublished),1)
        self.assertRaisesRegex(ValueError,'unissued',v.inspect,unpublished[0],p.scope)
        fresh=v.execute(p,root)
        self.assertIsNot(fresh,unpublished[0])
        self.assertEqual(v.inspect(fresh,p.scope).terminal_generation,2)
        v.release(fresh,p.scope)

    def test_atomic_retirement_cannot_teach_old_token_new_owner(self):
        p=v.plan(v.read(json.dumps(identity_raw()).encode()),('cue/retire',8,3))
        t=v.execute(p,constant())
        with self.assertRaises(KeyboardInterrupt):
            v.release(t,p.scope)   # One deletion makes both image and scope unavailable.
            raise KeyboardInterrupt()
        self.assertRaisesRegex(ValueError,'unissued',v.inspect,t,p.scope)
        next_=v.execute(p,constant())
        self.assertRaisesRegex(ValueError,'unissued',v.release,t,p.scope)
        self.assertEqual(v.inspect(next_,p.scope).terminal_generation,2)
        v.release(next_,p.scope)

    def test_owned_chain_scrub_precedes_reopening_lease(self):
        plan=v.plan(v.read(json.dumps(identity_raw()).encode()),('cue/owned-fault',10,0))
        root=constant()
        original_cancel=v._cancel
        diagnostic=[]
        observed=[]
        def inner_with_scratch(mutable):
            self.assertIsInstance(mutable,bytearray)
            self.assertEqual(len(mutable),16)
            raise MemoryError('private inner')
        def fault(source,inp,output,out,op):
            try:
                inner_with_scratch(output)
            except MemoryError as inner:
                outer=MemoryError('private outer')
                diagnostic.extend((inner,outer))
                raise outer from inner
        def at_release(claim):
            self.assertEqual(len(diagnostic),2)
            for x in diagnostic:
                for frame,_ in walk_tb(x.__traceback__):
                    if frame.f_code.co_name in ('inner_with_scratch','fault','_execute_owned'):
                        self.assertFalse(any(isinstance(y,bytearray) for y in frame.f_locals.values()))
                        self.assertFalse(frame.f_locals.get('private'))
            observed.append('private work frames already empty')
            original_cancel(claim)
        with patch.object(v,'run_stage',fault),patch.object(v,'_cancel',at_release):
            with self.assertRaises(MemoryError):
                v.execute(plan,root)
        self.assertEqual(observed,['private work frames already empty'])
        again=v.execute(plan,root)
        self.assertEqual(v.inspect(again,plan.scope).terminal_generation,2)
        v.release(again,plan.scope)

    def test_dead_provisional_token_keeps_owner_excluded_through_cause_scrub(self):
        plan=v.plan(v.read(json.dumps(identity_raw()).encode()),('cue/provisional',10,0))
        root=constant()
        original_issue=v._issue
        actual_clear=v.clear_frames
        observed=[]
        handles=[]
        private_error=[]
        def inner_with_scratch(mutable):
            self.assertIsInstance(mutable,bytearray)
            self.assertEqual(len(mutable),16)
            raise MemoryError('worker cause')
        def fault(claim,snapshot):
            token=original_issue(claim,snapshot)
            with self.assertRaisesRegex(ValueError,'unissued'):
                v.inspect(token,plan.scope)
            handles.append(ref(token))
            try:
                inner_with_scratch(bytearray(snapshot.branch))
            except MemoryError as inner:
                private_error.append(inner)
                raise MemoryError('failed after real provisional issue') from inner
        def observe(trace):
            actual_clear(trace)
            if not observed and handles and handles[0]() is None:
                # The outer owning frame just dropped the last token. The
                # chained inner frame still has work; do not reopen scope.
                frames=[frame for frame,_ in walk_tb(private_error[0].__traceback__)]
                self.assertTrue(any(isinstance(i,bytearray) and len(i)==16
                                    for f in frames for i in f.f_locals.values()))
                with self.assertRaises(v._Busy):
                    v._reserve(v._Claim(plan.scope))
                observed.append('dead provisional still owns scope while cause holds bytes')
        with patch.object(v,'_issue',fault),patch.object(v,'clear_frames',observe):
            with self.assertRaises(MemoryError):
                v.execute(plan,root)
        self.assertEqual(observed,['dead provisional still owns scope while cause holds bytes'])
        self.assertIsNone(handles[0]())
        self.assertFalse(any(isinstance(val,bytearray)
                             for frame,_ in walk_tb(private_error[0].__traceback__)
                             for val in frame.f_locals.values()))
        again=v.execute(plan,root)
        self.assertEqual(v.inspect(again,plan.scope).terminal_generation,2)
        v.release(again,plan.scope)

    def test_q8_boundaries(self):
        self.assertEqual((v.quant(1,2),v.quant(1,3),v.quant(2,3)),(1,0,1))
        self.assertEqual(v.quant((1<<64)-1,(1<<56)+1),255)
        with self.assertRaisesRegex(ValueError,'bounded quantizer'):
            v.quant(1<<64,1)

class ExactSource(unittest.TestCase):
    def test_full_global42_branch_three_terminal_points(self):
        r=receipt_plan((HERE/'global42-receipt.json').read_bytes())
        p=v.plan(r,('Global42/synthetic',5777597,0))
        self.assertEqual([x.output.slot for x in p.dispatches],[2,3,2,0,1,0,2])
        self.assertEqual(p.logical_bytes,589824)
        root=bytes(c for y in range(1024) for x in range(1024)
                   for c in ((13*x+5*y+x*y//23)%201+27,(x+29*y+x*y//31)%223+10,
                              (11*x+17*y+x*y//19)%59+26+(x//97)%14,3))
        f=v.execute(p,root)
        receipt=v.inspect(f,p.scope)
        self.assertEqual(len(receipt.transitions),15)
        self.assertEqual(receipt.transitions[-1],('terminal_readable',-1,6))
        self.assertEqual(v.presentation(f,p.scope,(1920,1080),(4,3),(486+240,197)),(147,48,138,255))
        self.assertEqual(v.presentation(f,p.scope,(1920,1080),(4,3),(240,0)),(27,10,109,255))
        q=(18,18,65536,65536)
        layers=(('add',q,(165,255,207)),('multiply',q,(250,245,250)))
        self.assertEqual(v.presentation(f,p.scope,(1920,1080),(4,3),(719+240,539),layers),(242,245,250,255))

if __name__=='__main__':unittest.main(verbosity=2)
