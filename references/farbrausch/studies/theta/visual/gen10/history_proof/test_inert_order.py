"""Private synthetic neutral ordering controls, no historical content."""
import unittest
from inert_order import B352,B416,B448,B449,B512,PROFILE,Token,Fence,Witness

TICKS=(B352,B416-1,B416,B448-1,B448,B449,B512-1,B512)

class Order(unittest.TestCase):
    def setUp(self):
        self.seed=Token('512','prior-slot','arbitrary neutral A',-1)
        self.w=Witness(TICKS,self.seed)

    def frame(self, i):
        w=self.w;w.begin(i,TICKS[i],PROFILE)
        prior=w.prior
        t=w.write('512',140392 if TICKS[i]<B416 else 148108,prior,'slot'+str(i));out=w.complete(t,Fence(t,True),'neutral '+str(i))
        w.consume('direct',139948 if TICKS[i]<B416 else 145860,out);w.finish();self.assertIs(w.prior,out)
        return out

    def through_final(self):
        for i in range(4):self.frame(i)
        w=self.w;w.begin(4,B448,PROFILE)
        t=w.write('512',148108,w.prior,'cross512');c=w.complete(t,Fence(t,True),'cross current')
        with self.assertRaises(ValueError):w.write('1024',146740,w.prior,'cross1024')
        with self.assertRaises(ValueError):w.write('1024',146740,c,w.prior.slot)
        t=w.write('1024',146740,c,'cross1024');f=w.complete(t,Fence(t,True),'final neutral')
        w.consume('bug',229848,f);w.finish();return f

    def test_exact_carry_and_retention(self):
        self.frame(0);before=self.frame(1)
        self.w.begin(2,B416,PROFILE)
        with self.assertRaises(ValueError):self.w.write('512',148108,self.seed,'new-slot')
        t=self.w.write('512',148108,before,'new-slot');after=self.w.complete(t,Fence(t,True),'next neutral')
        self.w.consume('direct',145860,after);self.w.finish();self.assertIs(self.w.prior,after)

    def test_failure_no_rotation_and_ticket_not_reusable(self):
        w=self.w;w.begin(0,B352,PROFILE);t=w.write('512',140392,self.seed,'pending')
        with self.assertRaises(ValueError):w.complete(t,Fence(t,False),'bad')
        with self.assertRaises(ValueError):w.finish()
        with self.assertRaises(ValueError):w.complete(t,Fence(t,True),'late success')
        w.abort();self.assertIs(w.prior,self.seed);self.assertEqual(w.next_epoch,0)
        w.begin(0,B352,PROFILE);other=w.write('512',140392,self.seed,'pending')
        with self.assertRaises(ValueError):w.complete(other,Fence(t,True),'stale')
        out=w.complete(other,Fence(other,True),'new');w.consume('direct',139948,out);w.finish()
        self.assertIs(w.prior,out)

    def test_writer_alias_wrong_owner_invalid_read_and_fence(self):
        w=self.w;w.begin(0,B352,PROFILE)
        for args in [('1024',146740,self.seed,'new'),('512',148108,self.seed,'new'),('512',140392,self.seed,self.seed.slot),('512',140392,Token('512','other','fake',-1),'new')]:
            with self.assertRaises(ValueError):w.write(*args)
        t=w.write('512',140392,self.seed,'new')
        with self.assertRaises(ValueError):w.consume('direct',139948,self.seed)
        with self.assertRaises(ValueError):w.complete(t,None,'B')
        out=w.complete(t,Fence(t,True),'B')
        with self.assertRaises(ValueError):w.consume('direct',139948,self.seed)
        w.consume('direct',139948,out);w.finish()

    def test_cross_writer_and_reader_lifetime(self):
        final=self.through_final();w=self.w
        for i in (5,6):
            w.begin(i,TICKS[i],PROFILE)
            with self.assertRaises(ValueError):w.release(final,True)
            with self.assertRaises(ValueError):w.consume('bug',229848,w.prior)
            last=w.consume('bug',229848,final);w.finish();self.assertIs(w.final,final)
        w.begin(7,B512,PROFILE)
        with self.assertRaises(ValueError):w.release(final, type(last)(last.epoch,last.occurrence,last.token))
        with self.assertRaises(ValueError):w.consume('bug',229848,final)
        with self.assertRaises(ValueError):w.release(final,False)
        w.release(final,last);w.finish();self.assertIsNone(w.final)
        with self.assertRaises(ValueError):w.begin(8,B512+1,PROFILE)

    def test_cross_writer_failure_does_not_commit_512(self):
        w=self.w
        for i in range(4):self.frame(i)
        old=w.prior;w.begin(4,B448,PROFILE)
        with self.assertRaises(ValueError):w.write('1024',146740,old,'wrong')
        t=w.write('512',148108,old,'new512');c=w.complete(t,Fence(t,True),'fresh512')
        with self.assertRaises(ValueError):w.finish()
        t=w.write('1024',146740,c,'new1024')
        with self.assertRaises(ValueError):w.complete(t,Fence(t,False),'failed1024')
        w.abort();self.assertIs(w.prior,old);self.assertIsNone(w.final)

    def test_more_than_one_synthetic_epoch_inside_final_writer_interval(self):
        ticks=TICKS[:5]+(B448+1,)+TICKS[5:]
        w=Witness(ticks,self.seed);self.w=w
        original=self.through_final();w.begin(5,B448+1,PROFILE)
        t=w.write('512',148108,w.prior,'second512');c=w.complete(t,Fence(t,True),'second current')
        with self.assertRaises(ValueError):w.consume('bug',229848,original)
        with self.assertRaises(ValueError):w.write('1024',146740,c,original.slot)
        t=w.write('1024',146740,c,'second1024');f=w.complete(t,Fence(t,True),'second final')
        w.consume('bug',229848,f);w.finish();self.assertIs(w.final,f)
        w.begin(6,B449,PROFILE)
        with self.assertRaises(ValueError):w.consume('bug',229848,original)
        w.consume('bug',229848,f);w.finish()

    def test_wrong_profile_seek_missing_seed_and_schedule(self):
        with self.assertRaises(ValueError):Witness(TICKS,None)
        with self.assertRaises(ValueError):Witness(TICKS,Token('512','x','seed',-1,'wrong'))
        with self.assertRaises(ValueError):Witness((B352,B448,B449,B512),self.seed)
        for args in [(0,B352,'wrong'),(1,B416-1,PROFILE),(0,B416,PROFILE)]:
            with self.assertRaises(ValueError):self.w.begin(*args)
        self.frame(0)
        with self.assertRaises(ValueError):self.w.begin(0,B352,PROFILE)

if __name__=='__main__':unittest.main()
