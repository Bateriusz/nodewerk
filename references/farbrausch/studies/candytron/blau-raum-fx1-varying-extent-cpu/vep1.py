"""Detached CPU VEP1 reference. No D3D12 interop, shared code, or product decoder."""
from dataclasses import dataclass
import json
from sys import exception as active_exception
from math import gcd
from threading import RLock
from traceback import clear_frames
from weakref import ref

ROOT=(1024,1024)
PROFILE='vep1-cpu-r1'

def must(ok,label):
    if not ok: raise ValueError(label)

def uint(n,lo,hi):
    return type(n) is int and lo<=n<=hi

def obj(x,*keys):
    must(type(x) is dict and set(x)==set(keys),'exact object fields')

def pairs(items):
    result={}
    for k,v in items:
        must(k not in result,'duplicate field')
        result[k]=v
    return result

def int_token(s):
    must(len(s)<=8,'overlong integer')
    return int(s)

def noninteger(_):
    raise ValueError('integer-only numeric token')

@dataclass(frozen=True)
class Store:
    op:str
    pool:int
    gain:int
    payload:tuple

@dataclass(frozen=True)
class Recipe:
    pools:tuple
    stores:tuple
    merge:str

def read(data):
    must(type(data) is bytes and 0<len(data)<=8192,'descriptor byte bound')
    # Grammar has a maximum of five structural ancestors. The preliminary
    # lexical bound is deliberately exact enough before allocating JSON nodes.
    depth=0
    quote=False
    esc=False
    for c in data:
        if esc:esc=False
        elif quote and c==92:esc=True
        elif c==34:quote=not quote
        elif not quote and c in (91,123):
            depth+=1
            must(depth<=5,'descriptor nesting bound')
        elif not quote and c in (93,125):
            depth-=1
            must(depth>=0,'unbalanced descriptor')
    must(depth==0 and not quote,'unclosed descriptor')
    raw=json.loads(data.decode('ascii'),object_pairs_hook=pairs,parse_int=int_token,
                   parse_float=noninteger,parse_constant=noninteger)
    obj(raw,'profile','pools','stores','merge')
    must(raw['profile']==PROFILE,'explicit CPU profile required')
    pp=raw['pools']
    must(type(pp) is list and len(pp)==2,'two extent classes')
    ss=raw['stores']
    must(type(ss) is list and 2<=len(ss)<=8,'two to eight stores')
    stores=[]
    for s in ss:
        must(type(s) is dict,'object stage')
        op=s.get('op')
        must(type(op) is str and op in ('subtract_q8','twopair_q5'),'unsupported CPU operation')
        field='rgb8' if op=='subtract_q8' else 'offset_q5'
        obj(s,'op','pool','gain',field)
        must(type(s[field]) is list,'array payload')
        if field=='offset_q5':must(all(type(x) is list for x in s[field]),'tap pair')
        values=tuple(s[field]) if field=='rgb8' else tuple(map(tuple,s[field]))
        stores.append(Store(op,s['pool'],s['gain'],values))
    must(all(type(p) is list for p in pp),'pool pair')
    return checked(Recipe(tuple(map(tuple,pp)),tuple(stores),raw['merge']))

def checked(r):
    must(type(r) is Recipe and type(r.pools) is tuple and len(r.pools)==2,'recipe')
    for p in r.pools:
        must(type(p) is tuple and len(p)==2 and all(uint(n,2,512) and not n&(n-1) for n in p),'pool axes')
    must(r.pools[0]<r.pools[1],'distinct lexically ordered pools')
    must(type(r.stores) is tuple and 2<=len(r.stores)<=8,'store count')
    seen=set()
    for s in r.stores:
        must(type(s) is Store and type(s.op) is str and s.op in ('subtract_q8','twopair_q5') and uint(s.pool,0,1)
             and type(s.payload) is tuple,'store operands')
        seen.add(s.pool)
        if s.op=='subtract_q8':
            must(uint(s.gain,0,1020) and len(s.payload)==3 and all(uint(u,0,255) for u in s.payload),'subtract operands')
        else:
            must(uint(s.gain,0,255) and len(s.payload)==4 and
                 all(type(v) is tuple and len(v)==2 and all(uint(u,-4096,4096) for u in v)
                     for v in s.payload),'tap operands')
    must(seen=={0,1} and type(r.merge) is str and r.merge in ('add','smooth'),'live pools and merge')
    return r

@dataclass(frozen=True)
class Lease:
    slot:int
    generation:int
    extent:tuple

@dataclass(frozen=True)
class Dispatch:
    source:Lease
    output:Lease
    overwritten:Lease|None

@dataclass(frozen=True)
class Plan:
    recipe:Recipe
    scope:tuple
    dispatches:tuple
    terminal:tuple
    logical_bytes:int

def plan(recipe,scope=('cue',0,0)):
    r=checked(recipe)
    must(type(scope) is tuple and len(scope)==3 and type(scope[0]) is str and
         1<=len(scope[0])<=64 and scope[0].isascii() and
         all(uint(x,0,2**32-1) for x in scope[1:]),'owner scope')
    root=source=Lease(-1,-1,ROOT)
    last={}
    stages=[]
    for generation,s in enumerate(r.stores):
        slot=s.pool*2 + int(source.slot==s.pool*2)
        out=Lease(slot,generation,r.pools[s.pool])
        stages.append(Dispatch(source,out,last.get(slot)))
        last[slot]=source=out
    logical_bytes=8*sum(a*b for a,b in r.pools)
    must(logical_bytes<=4*1024*1024,'private logical byte domain')
    return Plan(r,scope,tuple(stages),(root,source),logical_bytes)

def exact_lease(x):
    return (type(x) is Lease and uint(x.slot,-1,3) and uint(x.generation,-1,7)
            and type(x.extent) is tuple and len(x.extent)==2
            and all(uint(n,2,1024) for n in x.extent))


def exact_dispatch(d):
    return (type(d) is Dispatch and exact_lease(d.source) and exact_lease(d.output)
            and (d.overwritten is None or exact_lease(d.overwritten)))


def _require_plan(p):
    must(type(p) is Plan and type(p.dispatches) is tuple and len(p.dispatches)<=8
         and all(exact_dispatch(d) for d in p.dispatches) and type(p.terminal) is tuple
         and len(p.terminal)==2 and all(exact_lease(x) for x in p.terminal)
         and uint(p.logical_bytes,1,4*1024*1024),'derived plan/owner mismatch')
    canonical=plan(p.recipe,p.scope)
    must(p==canonical,'derived plan/owner mismatch')
    return canonical


class Ledger:
    """Abstract lease ordering. Names are CPU states, not barrier evidence."""
    def __init__(self,p):
        p=_require_plan(p)
        self.p=p
        self.i=0
        self.pending=None
        self.live={-1:(p.terminal[0],'readable')}
        self.events=[]
        self.closed=False

    def begin(self,d):
        must(not self.closed and self.pending is None and self.i<len(self.p.dispatches)
             and exact_dispatch(d) and d==self.p.dispatches[self.i],'wrong dispatch/order')
        prev=self.live.get(d.output.slot)
        must(d.source.slot!=d.output.slot and self.live.get(d.source.slot)==(d.source,'readable') and
             prev==(None if d.overwritten is None else (d.overwritten,'retired')),'alias/dead source/live overwrite')
        self.pending=d
        self.live[d.output.slot]=(d.output,'writing')
        self.events.append(('begin',d.output.generation,d.source.slot,d.output.slot,
                            None if d.overwritten is None else d.overwritten.generation))

    def complete(self,d,num_texels):
        must(exact_dispatch(d) and d==self.pending and
             uint(num_texels,1,512*512) and num_texels==d.output.extent[0]*d.output.extent[1],
             'incomplete producer')
        self.live[d.output.slot]=(d.output,'readable')
        if d.source.slot>=0:self.live[d.source.slot]=(d.source,'retired')
        self.events.append(('complete_rgb8',d.output.generation,num_texels))
        self.pending=None
        self.i+=1

    def finalize(self,root,branch):
        must(not self.closed and self.pending is None and self.i==len(self.p.dispatches) and
             (root,branch)==self.p.terminal and
             self.live.get(root.slot)==(root,'readable') and self.live.get(branch.slot)==(branch,'readable'),
             'wrong terminal owner or incomplete chain')
        self.events.append(('terminal_readable',root.generation,branch.generation))
        self.closed=True

def quant(n,d):
    must(0<=n<2**64 and 0<d<2**64,'bounded quantizer')
    q,r=divmod(n,d)
    return min(255,q+(r>=(d//2+d%2)))

def axis(n,d,size):
    i,k=divmod(n,d)
    return max(0,min(i,size-1)),max(0,min(i+1,size-1)),k

def sample(data,shape,point,step):
    w,h=shape;nx,ny=point;dx,dy=step
    left,right,u=axis(nx,dx,w);top,bottom,v=axis(ny,dy,h)
    idx=(4*(top*w+left),4*(top*w+right),4*(bottom*w+left),4*(bottom*w+right))
    wt=((dx-u)*(dy-v),u*(dy-v),(dx-u)*v,u*v)
    return tuple(sum(data[i+c]*k for i,k in zip(idx,wt,strict=True)) for c in range(3))

def run_stage(source,inp,output,out,op):
    sw,sh=inp;w,h=out
    dx,dy=64*w,64*h
    d=dx*dy*255
    for y in range(h):
        cy=32*((2*y+1)*sh-h)
        for x in range(w):
            cx=32*((2*x+1)*sw-w)
            if op.op=='subtract_q8':
                n=sample(source,inp,(cx,cy),(dx,dy))
                rgb=tuple(quant(max(0,a-b*dx*dy)*op.gain,d) for a,b in zip(n,op.payload,strict=True))
            else:
                r,s,t,u=(sample(source,inp,(cx+2*w*i,cy+2*h*j),(dx,dy)) for i,j in op.payload)
                rgb=tuple(quant(quant((a+b)*op.gain,d)*d+(c+e)*op.gain,d)
                          for a,b,c,e in zip(r,s,t,u,strict=True))
            at=(w*y+x)*4
            output[at:at+4]=bytes((*rgb,255))
    return w*h

class ExecutionError(RuntimeError):
    """Sanitized failure of an owned CPU transaction."""


class _Busy(ValueError):
    """Fixed scope conflict with no user-supplied payload."""


@dataclass(frozen=True)
class _Claim:
    scope:tuple


class Final:
    """Opaque identity capability. Ordinary construction cannot issue a result."""
    __slots__=('__weakref__',)


@dataclass(frozen=True)
class _Snapshot:
    scope:tuple
    root:bytes
    branch:bytes
    extent:tuple
    merge:str
    transitions:tuple
    terminal:Lease


@dataclass(frozen=True)
class _Provisional:
    claim:_Claim
    token_ref:object
    snapshot:_Snapshot


@dataclass(frozen=True)
class _Published(_Provisional):
    """Successfully handed off; only this state may expire automatically."""


@dataclass(frozen=True)
class Receipt:
    scope:tuple
    extent:tuple
    terminal_generation:int
    transitions:tuple


_PRESENT_ERRORS=frozenset(('pair operands','present bounds','ordered immutable layer codes','typed layer',
                           'layer operands','layer order','nonempty viewport','terminal reduced denominator',
                           'bounded quantizer'))


def _classify(error,allow_present_validation=False):
    if type(error) is _Busy:return ValueError,'scope already owns a CPU transaction'
    if isinstance(error,MemoryError):return MemoryError,None
    if isinstance(error,KeyboardInterrupt):return KeyboardInterrupt,None
    if isinstance(error,SystemExit):
        return SystemExit,error.code if error.code is None or type(error.code) is int else 1
    if isinstance(error,GeneratorExit):return GeneratorExit,None
    if not isinstance(error,Exception):return BaseException,None
    if allow_present_validation and type(error) is ValueError and len(error.args)==1 and        type(error.args[0]) is str and error.args[0] in _PRESENT_ERRORS:
        return ValueError,error.args[0]
    return ExecutionError,'VEP1 CPU transaction failed'


def _raise_fresh(failure,detail):
    # A caller may itself be handling an unrelated exception. A bare
    # re-raise after scrubbing the fresh instance drops that implicit
    # context too, never forwarding a private handler's chain.
    try:
        if detail is not None or failure is SystemExit:raise failure(detail) from None
        raise failure() from None
    except BaseException as fresh:
        fresh.__context__=fresh.__cause__=None
        raise


def _registry():
    lock=RLock()
    state={}

    def reserve(claim):
        with lock:
            scope=claim.scope
            live=state.get(scope)
            if live is not None and not (type(live) is _Published and live.token_ref() is None):
                raise _Busy()
            state[scope]=claim

    def cancel(claim):
        with lock:
            entry=state.get(claim.scope)
            if entry is claim or (type(entry) in (_Provisional,_Published) and entry.claim is claim):
                del state[claim.scope]

    def issue(claim,snapshot):
        with lock:
            scope=claim.scope
            must(scope==snapshot.scope and state.get(scope) is claim,'invalid issuance scope')
            token=Final()
            def expired(dead):
                with lock:
                    entry=state.get(scope)
                    if type(entry) is _Published and entry.token_ref is dead:
                        del state[scope]
            # Still a worker-owned state, even if its provisional token
            # dies while unwinding a later error. Only commit arms expiry.
            state[scope]=_Provisional(claim,ref(token,expired),snapshot)
            return token

    def commit(claim,token):
        with lock:
            entry=state.get(claim.scope)
            must(type(entry) is _Provisional and entry.claim is claim and
                 entry.token_ref() is token,'invalid result handoff')
            state[claim.scope]=_Published(claim,entry.token_ref,entry.snapshot)

    def lookup(token,scope):
        # Caller holds the lock across the entire read/retirement operation.
        must(type(token) is Final and type(scope) is tuple and len(scope)==3 and
             type(scope[0]) is str and 1<=len(scope[0])<=64 and scope[0].isascii() and
             all(uint(n,0,2**32-1) for n in scope[1:]),'unissued final or wrong scope')
        val=state.get(scope)
        must(type(val) is _Published and val.token_ref() is token and
             val.snapshot.scope==scope,'unissued final or wrong scope')
        return val.snapshot

    def inspect(token,scope):
        with lock:
            val=lookup(token,scope)
            try:
                return Receipt(val.scope,val.extent,val.terminal.generation,val.transitions)
            except BaseException as error:
                failure,detail=_classify(error)
                clear_frames(error.__traceback__)
            finally:
                val=None
        _raise_fresh(failure,detail)

    def present(token,scope,extent,aspect,xy,layers=()):
        with lock:
            val=lookup(token,scope)
            try:
                return _present_snapshot(val,extent,aspect,xy,layers)
            except BaseException as error:
                failure,detail=_classify(error,allow_present_validation=True)
                clear_frames(error.__traceback__)
            finally:
                val=None
        _raise_fresh(failure,detail)

    def release(token,scope):
        with lock:
            lookup(token,scope)
            del state[scope]

    return reserve,cancel,issue,commit,inspect,present,release


_reserve,_cancel,_issue,_commit,inspect,presentation,release=_registry()


def _freeze(active):
    return bytes(active)


def _execute_owned(p,claim,root):
    tracker=Ledger(p)
    private={}
    active=frozen=None
    try:
        for i,(w,h) in enumerate(z for q in p.recipe.pools for z in (q,q)):
            private[i]=bytearray(w*h*4)
        for d,op in zip(p.dispatches,p.recipe.stores,strict=True):
            tracker.begin(d)
            source=d.source
            texels=run_stage(root if source.slot<0 else private[source.slot],source.extent,
                             private[d.output.slot],d.output.extent,op)
            tracker.complete(d,texels)
        a,b=p.terminal
        tracker.finalize(a,b)
        active=private.pop(b.slot)
        private.clear()
        frozen=_freeze(active)
        active=None
        must(type(frozen) is bytes and len(frozen)==4*b.extent[0]*b.extent[1],
             'freeze receipt size')
        return _issue(claim,_Snapshot(p.scope,root,frozen,b.extent,p.recipe.merge,tuple(tracker.events),b))
    finally:
        # Tombstone the arena even when a store, freeze or issuance raises.
        private.clear()
        active=frozen=None


def _scrub_owned_errors(error,caller_context):
    # Preserve the surrounding application's own exception chain, never
    # scrub it as if it were built inside this arena transaction.
    pending=[error]
    seen=set()
    while pending:
        item=pending.pop()
        if item is caller_context or id(item) in seen:continue
        seen.add(id(item))
        clear_frames(item.__traceback__)
        if item.__cause__ is not None:pending.append(item.__cause__)
        if item.__context__ is not None:pending.append(item.__context__)
        if isinstance(item,BaseExceptionGroup):pending.extend(item.exceptions)


def execute(p,root):
    must(type(root) is bytes and len(root)==4*ROOT[0]*ROOT[1],'exact immutable RGBA8 root')
    p=_require_plan(p)
    claim=_Claim(p.scope)
    caller_context=active_exception()
    try:
        # The failure cleanup covers interruption inside reserve as well
        # as between reserve returning and entering the owning execution.
        _reserve(claim)
        token=_execute_owned(p,claim,root)
        # The arena owner has unwound; no mutable work remains. Promote
        # only this exact live provisional token immediately before return.
        _commit(claim,token)
        return token
    except BaseException as error:
        # Keep exclusion until no executed work frame (including a
        # retained inner cause) can still own the old private buffers.
        _scrub_owned_errors(error,caller_context)
        failure,detail=_classify(error)
        _cancel(claim)
    _raise_fresh(failure,detail)


def _present_snapshot(final,extent,aspect,xy,layers=()):
    must(all(type(p) is tuple and len(p)==2 for p in (extent,aspect,xy)),'pair operands')
    w,h=extent;a,b=aspect;x,y=xy
    must(uint(w,2,8192) and uint(h,2,8192) and uint(a,1,65535) and uint(b,1,65535)
         and gcd(a,b)==1 and uint(x,0,w-1) and uint(y,0,h-1),'present bounds')
    must(type(layers) is tuple and len(layers)<=2,'ordered immutable layer codes')
    for layer in layers:
        must(type(layer) is tuple and len(layer)==3,'typed layer')
        blend,rect,rgb=layer
        must(type(blend) is str and blend in ('add','multiply') and type(rect) is tuple and len(rect)==4
             and all(uint(i,0,65536) for i in rect) and rect[0]<rect[2] and rect[1]<rect[3]
             and type(rgb) is tuple and len(rgb)==3 and all(uint(i,0,255) for i in rgb),'layer operands')
    must(len(layers)!=2 or (layers[0][0],layers[1][0])==('add','multiply'),'layer order')
    w0,h0=min(w,h*a//b),min(h,w*b//a);pw,ph=final.extent
    must(w0>0 and h0>0,'nonempty viewport')
    gx,gy=gcd(w0,1024,pw),gcd(h0,1024,ph)
    dx,dy=2*w0//gx,2*h0//gy;den=dx*dy
    must(0<den<=2**24,'terminal reduced denominator')
    x-=(w-w0)//2;y-=(h-h0)//2
    if not(0<=x<w0 and 0<=y<h0):return (0,0,0,255)
    def src(data,p):
        sx,sy=p
        return sample(data,p,(((2*x+1)*sx-w0)//gx,((2*y+1)*sy-h0)//gy),(dx,dy))
    main,branch=src(final.root,ROOT),src(final.branch,final.extent)
    if final.merge=='smooth':
        rgb=tuple(quant(v*(255*den-n)+255*n*den,255*den*den) for v,n in zip(main,branch,strict=True))
    else:
        rgb=tuple(quant(a+b,den) for a,b in zip(main,branch,strict=True))
    edge=lambda v,e:max(0,min(e,-((65536-2*e*v)//131072)))
    for op,rect,l in layers:
        left,top,right,bottom=(edge(v,e) for v,e in zip(rect,(w0,h0,w0,h0),strict=True))
        if left<=x<right and top<=y<bottom:
            rgb=tuple(min(255,a+b) if op=='add' else quant(a*b,255) for a,b in zip(rgb,l,strict=True))
    return (*rgb,255)
