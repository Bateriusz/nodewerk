"""Passive source accounting. No CLI, cache, parser, mutable global budget or product hook.

Trusted in-process coordinator supplies already admitted, immutable source/parts
bytes, not a purported serialized certificate. The small RPT7 argument adapter
validates its own directory/group/row membership; this is NOT full RPT7 admission.
Packed storage, actual source bytes and bounded Python object counts are separate;
nothing here claims exact Python RSS. Only commit releases generated source.
"""
import hashlib
import struct
from threading import Lock, current_thread

MIB = 1024 * 1024
MAX_META = 2 * MIB
MAX_WORD = 0xffffffff
MAX_GENERATION = (1 << 64) - 1
_SECTIONS = 6  # RES, PARM, RSIG, INIT, SHDR, FRAM
_HEADER = struct.Struct('<36I')
_GROUP = struct.Struct('<8I')
_DRAW = struct.Struct('<20I')
_WORD = struct.Struct('<II')
_RULES = ((1,4),(1,12),(1,8),(1,8),(1,8),(1,4),(1,64))
# Stock source literal boundaries, byte-identical to hierarchy_program._arguments.
_PREFIX = (b'// Source-selected NW06 procedural raster; no serialized geometry or pixels.\n'
           b'\nBuffer<uint> Parts:register(t8);\nRWBuffer<uint> Args:register(u17);\n'
           b'[numthreads(64,1,1)]\n\nvoid RasterArgumentsCS(uint3 id:SV_DispatchThreadID){\n'
           b'    uint i=id.x;\n    if(i<5u)Args[i]=i==0u?Parts[')
_SUFFIX = b'u]:i==1u?1u:0u;\n}\n'
_NEXT = 0
_LOCK = Lock()


class Refusal(ValueError):
    pass


def _need(condition, reason):
    if not condition:
        raise Refusal(reason)


def _uint(n, maximum, name):
    _need(type(n) is int and 0 <= n <= maximum, name)
    return n


def _generation():
    global _NEXT
    with _LOCK:
        _need(_NEXT < MAX_GENERATION, 'generation exhausted')
        _NEXT += 1
        return _NEXT


def _uint_width(n):
    k = 1
    while n >= 10:
        n //= 10
        k += 1
    return k


def _metadata_size(banks, roles, occurrences):
    # 64 packed bytes/role + two bounded pointer arrays during successful
    # result transfer. 56 packed bytes/bank + source/table reference slots.
    # Up to 16 B per occurrence. Includes fixed list headers, transaction
    # scalars and single outstanding grant in the 1024 B bookkeeping allowance.
    return 1024 + 80*banks + 80*roles + 16*occurrences


def _tape_bytes(terms, available):
    _uint(terms, 65536, 'too many tape terms')
    _need(terms <= available//8, 'tape metadata envelope')
    return 8*terms


def _sections(x):
    _need(type(x) is tuple and len(x) == _SECTIONS, 'section cardinality')
    for n in x:
        _uint(n,4096,'section record limit')
    return x


def repeated_bank(kind, a, ax, b, bx):
    """Ownership rule only: does not admit any SDF emitter."""
    _need(type(kind) is str and kind in ('raster','sdf') and type(a) is bytes and type(b) is bytes and
          all(type(e) is tuple and len(e)==2 and all(type(v) is int for v in e) for e in (ax,bx)),
          'invalid owned source')
    return kind == 'raster' and ax == bx and a == b


def _parts(parts, owner, extent):
    """Validate the restricted role's declared storage and group/draw shape.
    Upstream must independently validate geometry, materials and other roles.
    """
    _need(type(parts) is bytes and 144 <= len(parts) <= 6672 and len(parts)%4 == 0,
          'parts byte extent')
    h = _HEADER.unpack_from(parts)
    _need(h[:4] == (0x37545052,2,len(parts),owner) and owner != 0 and
          h[13:15] == extent, 'table identity/extent')
    counts = h[4:11]; start = 144
    for i,(n,(lo,hi)) in enumerate(zip(counts,_RULES,strict=True)):
        stride = 80 if i == 6 else 32
        _need(lo <= n <= hi and h[25+i] == start and not start%4 and
              n <= (len(parts)-start)//stride, 'parts directory')
        start += n*stride
    _need(start == len(parts), 'trailing parts data')
    end = placements = 0
    for g in range(counts[2]):
        gid,proto,scene,mat,per,first,size,bank = _GROUP.unpack_from(parts,h[27]+32*g)
        _need(g==gid and proto<counts[0] and scene<counts[1] and bank>0 and
              1<=per<=2 and mat<=counts[3]-per and first==end and
              0<size<=counts[6]-first and size%per==0,'group ownership')
        for previous in range(g):
            older=_GROUP.unpack_from(parts,h[27]+32*previous)
            _need(older[2]!=scene and older[7]!=bank,'shared group leaf or bank owner')
        sid,_,_,_,bank2,ninstances,_,_= _GROUP.unpack_from(parts,h[26]+32*scene)
        prototype=_GROUP.unpack_from(parts,h[25]+32*proto)
        _need(sid==scene and prototype[0]==proto,'scene/prototype identity')
        for mi in range(counts[3]):
            m=_GROUP.unpack_from(parts,h[28]+32*mi)
            _need(m[0]==mi and (m[3]==proto)==(mat<=mi<mat+per) and
                  (m[3]!=proto or m[4]==mi-mat),'material range identity')
        _need(bank==bank2 and size//per==ninstances and 1<=ninstances<=32 and
              ninstances<=32-placements,'group placement')
        for j in range(size):
            row=_DRAW.unpack_from(parts,h[31]+80*(first+j))
            ordinal=j%per
            material=_GROUP.unpack_from(parts,h[28]+32*(mat+ordinal))
            if ordinal==0:
                argument=row[1]
                _need(argument!=0 and all(struct.unpack_from('<I',parts,h[31]+80*k+4)[0]!=argument
                                        for k in range(first+j)),'argument owner alias')
            _need(row[1:8]==(argument,prototype[1],prototype[2],0,prototype[4],0,prototype[3]) and
                  row[10]==1 and row[14]==material[2] and row[0]==first+j and row[8]==bank and row[9]==j//per and row[15]==g and
                  row[16]==proto and row[17]==mat+j%per and row[18]==scene and
                  row[19]==j%per,'draw row belongs to another placement')
        placements+=ninstances;end+=size
    _need(end==counts[6], 'unowned draw rows')
    return h,placements


def _words(parts, h):
    # Small generator with constant live state, bounded only by reviewed wire
    # counts (<=8 groups, <=32 placements); not an externally supplied iterable.
    for g in range(h[6]):
        _,_,_,_,per,first,size,_ = _GROUP.unpack_from(parts,h[27]+32*g)
        for k in range(0,size,per):
            start=h[31]+80*(first+k)
            target=start//4+5
            _need(not start%4 and 0<=target<=MAX_WORD and
                  start<=4*target and 4*target+4<=start+80<=len(parts),'parts argument index')
            yield target


def _step(fn):
    def run(self,*args,**kwargs):
        signal=None
        try:return fn(self,*args,**kwargs)
        except Refusal as e:
            reason=e.args[0]  # module-owned constant, never user HLSL/text
        except Exception:
            reason='internal transaction failure'
        except KeyboardInterrupt:
            signal=KeyboardInterrupt
        except GeneratorExit:
            signal=GeneratorExit
        except SystemExit as exc:
            signal=SystemExit
            exit_code=exc.code if type(exc.code) is int or exc.code is None else 1
        except BaseException:
            reason='internal transaction cancellation'
        if self._state not in ('ABORTED','COMMITTED'):
            self._discard()
        # Outside the exception handler: do not hand the caller an emitter
        # traceback retaining the work buffer/tape of a failed transaction.
        if signal is SystemExit:
            raise SystemExit(exit_code) from None
        if signal is not None:
            raise signal() from None
        raise Refusal(reason) from None
    def guarded(self,*args,**kwargs):
        # Thread objects (unlike thread IDs) are not reused. A rejected
        # watchdog or reentrant caller must not abort the owner's transaction.
        _need(current_thread() is self._worker, 'foreign session worker')
        _need(not self._busy, 'nested session operation')
        self._busy=True
        try:return run(self,*args,**kwargs)
        finally:self._busy=False
    return guarded


class Session:
    """Closed first profile: pre-plan one set of exact immutable RPT7 sources.
    No callbacks, external I/O, arbitrary source strings or non-raster emission.
    One owning worker, no cross-worker or reentrant mutations. A watchdog may
    ask the worker to stop; only the owner may abort between API calls. An
    interruption raised inside the emitter aborts and invalidates the session.
    Private implementation fields are not a process boundary.
    All six declared counts are trusted G2 producer inputs, not a package parser.
    """
    def __init__(self, *, role_limit=512*1024, bank_limit=8*MIB, retained_limit=16*MIB,
                 live_limit=8*MIB, meta_limit=2*MIB, raw_limit=8*MIB):
        self._worker=current_thread();self._busy=False
        self._state='NEW';self._gen=_generation()
        self._lim=tuple(_uint(n,m,'invalid policy') for n,m in
            ((role_limit,512*1024),(bank_limit,8*MIB),(retained_limit,16*MIB),
             (live_limit,8*MIB),(meta_limit,2*MIB),(raw_limit,8*MIB)))
        self._raw=self._meta=self._keep=self._live=self._active=0
        self._banks=self._roles=self._occ=self._refs=self._out=self._token=None

    @property
    def state(self):
        _need(current_thread() is self._worker,'foreign session worker')
        return self._state

    @property
    def usage(self):
        _need(current_thread() is self._worker,'foreign session worker')
        return self._raw,self._meta,self._keep,self._active,self._live

    def _discard(self):
        self._banks=self._roles=self._occ=self._refs=self._out=self._token=None
        self._raw=self._meta=self._keep=self._live=self._active=0
        self._state='ABORTED'

    @_step
    def open(self, banks, roles, occurrences, expected_sections):
        _need(self._state=='NEW','open once')
        _uint(banks,128,'bank slots');_uint(roles,4096,'role slots');_uint(occurrences,4096,'occurrences')
        _need(0<banks<=occurrences and banks<=roles,'empty or inconsistent counts')
        self._wanted=_sections(expected_sections)
        _need(self._wanted[4]==roles and self._wanted[5]>=occurrences,'SHDR or occurrence FRAM declaration')
        self._nb,self._nr,self._no=banks,roles,occurrences
        self._meta=_metadata_size(banks,roles,occurrences)
        _need(self._meta<=self._lim[4],'aggregate packed metadata')
        self._banks=bytearray(56*banks);self._roles=bytearray(64*roles);self._occ=bytearray(16*occurrences)
        self._refs=[None]*(2*banks);self._out=[None]*roles
        self._b=self._r=self._o=self._expected_bytes=self._done=self._next=0
        self._state='OPEN'

    @_step
    def add_raster(self, source, extent, parts, owner):
        _need(self._state=='OPEN' and self._next==0 and self._done==0 and
              self._o<self._no,'catalog already started')
        _need(type(source) is bytes and 0<len(source)<=4*MIB and type(parts) is bytes,
              'invalid immutable source')
        _uint(owner,MAX_WORD,'table owner')
        _need(type(extent) is tuple and len(extent)==2 and all(type(v) is int for v in extent) and
              extent in ((1920,1080),(2560,1440),(3840,2160)),'unsupported extent')
        for i in range(self._b):
            w,h,old=struct.unpack_from('<III',self._banks,56*i)
            if repeated_bank('raster',self._refs[2*i],(w,h),source,extent):
                _need(owner==old and self._refs[2*i+1]==parts,'reentry changed normalized table')
                struct.pack_into('<I',self._occ,16*self._o,i);self._o+=1
                return i
        _need(self._b<self._nb and len(parts)<=6672 and
              len(source)+len(parts)<=self._lim[5]-self._raw,'owner or captured input budget')
        hdr,count=_parts(parts,owner,extent)
        _need(count<=self._nr-self._r,'role capacity')
        base=self._r;total=0
        for word in _words(parts,hdr):
            length=len(_PREFIX)+_uint_width(word)+len(_SUFFIX)
            _need(length<=self._lim[0] and length<=self._lim[1]-total and
                  length<=self._lim[2]-self._expected_bytes and length<=self._lim[3]//2,
                  'planned source budget')
            _tape_bytes(3,self._lim[4]-self._meta)
            struct.pack_into('<IIII',self._roles,64*self._r,self._b,word,length,0)
            total+=length;self._r+=1;self._expected_bytes+=length
        _need(base+count==self._r,'unstable row count')
        struct.pack_into('<IIIIII',self._banks,56*self._b,*extent,owner,base,count,total)
        self._refs[2*self._b]=source;self._refs[2*self._b+1]=parts
        self._raw+=len(source)+len(parts)
        struct.pack_into('<I',self._occ,16*self._o,self._b);self._o+=1;self._b+=1
        return self._b-1

    @_step
    def begin(self,bank):
        _need(self._state=='OPEN','no open catalog')
        _uint(bank,self._nb,'bank number')
        _need(self._state=='OPEN' and self._token is None and (self._b,self._r,self._o)==
              (self._nb,self._nr,self._no) and bank==self._done<self._nb,'bank order or incomplete catalog')
        self._state='ACTIVE';self._active=0

    @_step
    def claim(self):
        _need(self._state=='ACTIVE' and self._token is None and self._next<self._r,'unexpected role claim')
        b,_,_,used=struct.unpack_from('<IIII',self._roles,64*self._next)
        _need(b==self._done and used==0,'no role for bank')
        # Identity (not a caller tuple) and current generation prevent replay.
        self._token=(self._gen,self._next,object())
        return self._token

    @_step
    def emit(self,token):
        _need(self._state=='ACTIVE' and self._token is not None and token is self._token,'stale or foreign capability')
        pos=64*self._next;b,word,n,used=struct.unpack_from('<IIII',self._roles,pos)
        _need(b==self._done and not used and n<=self._lim[1]-self._active and
              n<=self._lim[2]-self._keep-self._active and n<=self._lim[3]//2,'live source budget')
        t=_tape_bytes(3,self._lim[4]-self._meta);self._meta+=t
        tape=bytearray(t);_WORD.pack_into(tape,0,0,0);_WORD.pack_into(tape,8,1,word);_WORD.pack_into(tape,16,0,1)
        self._live=2*n;buf=bytearray(n);out=memoryview(buf);at=0
        for op,value in _WORD.iter_unpack(tape):
            if op==0:
                raw=(_PREFIX,_SUFFIX)[value];out[at:at+len(raw)]=raw;at+=len(raw)
            else:
                width=_uint_width(value);end=at+width
                for j in range(end-1,at-1,-1):
                    value,d=divmod(value,10);out[j]=48+d
                at=end
        out.release();del out,tape;self._meta-=t
        _need(at==n,'emitter drift')
        data=bytes(buf);del buf;self._out[self._next]=data
        self._active+=n;self._live=0
        struct.pack_into('<I',self._roles,pos+12,1)
        self._roles[pos+16:pos+48]=hashlib.sha256(data).digest()
        self._next+=1;self._token=None

    @_step
    def seal(self):
        _need(self._state=='ACTIVE' and self._token is None,'unresolved role')
        _,_,_,base,cnt,total=struct.unpack_from('<IIIIII',self._banks,56*self._done)
        _need(base+cnt==self._next and total==self._active,'incomplete bank')
        self._keep+=self._active;self._active=0;self._done+=1;self._state='OPEN'

    @_step
    def commit(self, actual_sections):
        _need(self._state=='OPEN' and self._done==self._nb and self._next==self._nr and
              self._keep==self._expected_bytes and _sections(actual_sections)==self._wanted,
              'final section/role mismatch')
        for i,body in enumerate(self._out):
            pos=64*i
            n,used=struct.unpack_from('<II',self._roles,pos+8)
            _need(used==1 and type(body) is bytes and len(body)==n and
                  hashlib.sha256(body).digest()==self._roles[pos+16:pos+48],
                  'final private source identity')
        result=tuple(self._out)
        self._banks=self._roles=self._occ=self._refs=self._out=self._token=None
        self._raw=self._meta=self._keep=self._live=self._active=0
        self._state='COMMITTED'
        return result

    @_step
    def abort(self):
        _need(self._state not in ('ABORTED','COMMITTED'),'already terminal')
        self._discard()
