"""Small independent first-exposure regression and source-clock check. No render, CI or GPU."""
import argparse, hashlib, struct, sys
from pathlib import Path
from derive import NAMES, build, inspect, need
def check(inputs,repo):
 sys.path.insert(0,str(repo/'tools')); data={n:inspect((inputs/n).read_bytes(),n) for n in NAMES}
 canonical=data['debris_9241.k'];need(canonical==data['debris_9241_c.k'],'structural corroboration')
 fp=lambda n:struct.unpack('<f',struct.pack('<f',n))[0]
 start=2350324;stop=2585357;seed=fp(.075);h=hashlib.sha256()
 for t in range(start,stop):
  q=(t*44100//48000)*65536//(1687*8);frac=fp((q-(160<<16))/(16<<16))
  h.update(struct.pack('<f',fp(seed+fp(frac*fp(1-seed)))))
 need(h.hexdigest()=='990ea594d017586d6d5b0fa3a05fae68cdede3c939458714df38e04698b34a61','canonical Buzz clock')
 result=build(canonical,repo).encode()
 need(result==Path(__file__).with_name('event72-first.nwgraph').read_bytes() and hashlib.sha256(result).hexdigest()=='0e2b11943b3f7d0b0f1a95e866fa29b1ab8a184e9c65597ebbe5ac20c826b849','frozen exposure')
 print('PASS canonical Buzz=1 (235033 samples); secondary Buzz=0 geometry/rows only; exact original study graph.')
if __name__=='__main__':
 a=argparse.ArgumentParser();a.add_argument('source',type=Path);a.add_argument('repo',type=Path);ns=a.parse_args();check(ns.source,ns.repo)
