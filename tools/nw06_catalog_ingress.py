"""Private G2a lexical closure, not producer admission. No compiler imports.

The caller supplies a pinned trusted-local Linux directory fd (not an
automount or an untrusted filesystem). The returned receipt has no raw or
decoded buffers or authority to feed G1. Only a separate, closed, typed
consumer could resolve source-window-pending and admit an emitter.
"""
import hashlib
import json
import os
import re
import stat
import struct
from contextlib import contextmanager
from typing import NamedTuple

MIB = 1024**2
END_MAX = 0xfffffffe
_PROFILE = (b'nw.common.d3d12.fl12_0.sm6_0.v1',
            b'sha256:v1:d2c53aeaebb76024b3ec89f59814a00e84aaa5131e190a802ede0a956302e17a')
_CAPS = dict(members=64, raw=8*MIB, member=4*MIB, line=256*1024,
             lines=16384, nodes=2048, inputs=4096, graph_tokens=65536,
             json_spans=524288, visits=2097152, depth=16,
             clock=4096, clock_spans=256, clock_visits=512, metadata=2*MIB, receipt=64*1024)
_NAME = re.compile(rb'[a-z][a-z0-9_]{0,63}(?:[.-][a-z0-9_]+)*\Z', re.ASCII)
_IDENT = re.compile(rb'[a-z][a-z0-9_]{0,63}\Z', re.ASCII)
_OP = re.compile(rb'nw\.[a-z][a-z0-9_.]{0,120}@[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}\Z')
_LOWERHEX = re.compile(rb'[a-f0-9]{64}\Z')
_UINT = re.compile(rb'[0-9]{1,10}\Z')
_NUM = re.compile(rb'-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?')
_PHYS = re.compile(rb'[\t -~]*\Z')
_LAYOUT = re.compile(rb'[+-]?(?:[0-9]{1,8}(?:\.[0-9]{1,8})?|\.[0-9]{1,8})\Z')
_RESERVED = frozenset((b'con', b'prn', b'aux', b'nul',
                       *(('com%d' % n).encode() for n in range(1,10)),
                       *(('lpt%d' % n).encode() for n in range(1,10))))
_PREFIX = b'nw.film.'
_NODE_ROW=struct.Struct('<64s128sBB')
_FIELD_ROW=struct.Struct('<B64s192s64s')
_MEMBER_ROW=struct.Struct('<112sQQB')
_KEY_ROW=struct.Struct('<II')
_GRAPH_BYTES=128*(_NODE_ROW.size+32*_FIELD_ROW.size)
_GRAPH_SCRATCH=32*64+128
_CUE_ROW=struct.Struct('<112s96sII')
_PTR=struct.calcsize('P')
_TICKS=struct.Struct('<II')
# The typed roster, score peer/hash, one padded+trimmed peer during lookup
# and fixed clock/count scalars remain reserved through capture and freeze.
_ROOT_LIVE=64*_CUE_ROW.size+112+64+2*112+4*8
_ROOT_SCRATCH=128+12+2*_CUE_ROW.size+_FIELD_ROW.size
# Freeze measures the immutable receipt byte payload and bounded pointer
# slots (including simultaneous builder/final row references), not Python
# object headers. Fixed scratch covers one unpacked row and digest handoff.
_RECEIPT_CORE=1024
_RECEIPT_CUE=112+96+4*8+8*_PTR
_RECEIPT_MEMBER=112+64+8+6*_PTR
_MEMBER_BYTES=64*_MEMBER_ROW.size
_CAPTURE_BYTES=_MEMBER_BYTES+64*_PTR # fixed raw-reference slots, separate from raw bytes
_JSON_KEY_BYTES=16*128*_KEY_ROW.size
# Fixed wrapper counts (max 128 DFS iterators, 16 JSON frames, 64 members
# and 64 receipt rows) and two bounded line/token arenas are not a Python RSS
# metric. No data-sized object/map per edge or JSON token survives.
_ROOT = {
    b'compose': ((), (b'clock', b'clips', b'titles', b'score')),
    b'clock': ((b'rate', b'width', b'height'), ()),
    b'clip_begin': ((), ()),
    b'clip': ((b'label', b'production', b'duration', b'local_start'), (b'previous',)),
    b'title_begin': ((), ()),
    b'score': ((b'source', b'sha256'), ()),
}
_JSON = {
    **{(b'nw.camera.tracked',v):(b'recipe',) for v in (2,3,4)},
    **{(b'nw.mesh.indexed_cage',v):(b'recipe',) for v in (1,2,3)},
    **{(b'nw.texture.layered',v):(b'recipe',) for v in (1,2,3,4)},
    **{(b'nw.scene.affine',v):(b'transforms',) for v in (1,3,5,6,7)},
    **{(b'nw.render.raster_passes',v):(b'rgb_filter',b'screen_layers') for v in (5,6,7,8,9,10)},
    (b'nw.render.raster_passes',1):(b'screen_layers',),
    (b'nw.render.raster_passes',11):(b'draw_groups',b'rgb_filter',b'screen_layers'),
    (b'nw.scene.repeated_affine',2):(b'recipe',),
    (b'nw.material.raster_pass',1):(b'projection_translation_track',),
    (b'nw.shader.film',1):(b'production',b'scene'),
}
_CLOCK = {
    'format':'nw13.instrument-sequence','version':2,'tick_rate_hz':48000,
    'duration_ticks':0,
    'instruments':[{'id':'tone','waveform':'sine','gain':0,'pan':0,'seed':4,
                    'filter':{'type':'one_pole_lowpass','cutoff_hz':8000},
                    'envelope':{'attack_ticks':24,'decay_ticks':0,'sustain':1,'release_ticks':48}}],
    'tracks':[{'id':'clock_only','bus':'music','notes':[{'tick':0,'duration':24,
               'instrument':'tone','frequency_millihz':330000,'velocity':0}]}],
}

class Refusal(ValueError):
    """Opaque reason; never contains caller file bytes or a raw path."""


def need(ok, reason):
    if not ok:
        raise Refusal(reason)


class _Gauge:
    def __init__(self, lower):
        self.cap = _CAPS.copy()
        need(type(lower) is dict or lower is None,'invalid policy')
        if lower is not None:
            need(len(lower)<=len(_CAPS),'invalid policy')
            for k,v in lower.items():
                need(type(k) is str and k in _CAPS and type(v) is int and
                     0<=v<=_CAPS[k], 'invalid policy')
                self.cap[k]=v
        self.used = dict.fromkeys(('members','raw','lines','nodes','inputs','graph_tokens',
                                   'json_spans','visits','clock_spans','clock_visits','metadata','receipt'),0)
        self.live_metadata=0

    @contextmanager
    def hold(self,n):
        need(n<=self.cap['metadata']-self.live_metadata,'metadata budget')
        self.live_metadata+=n
        self.used['metadata']=max(self.used['metadata'],self.live_metadata)
        try:
            yield
        finally:
            self.live_metadata-=n

    def pay(self, key, amount=1):
        need(amount<=self.cap[key]-self.used[key],key+' budget')
        self.used[key]+=amount


def _peer(name, suffix):
    need(type(name) is bytes and 0<len(name)<=112 and name.endswith(suffix)
         and _NAME.fullmatch(name) and name.partition(b'.')[0] not in _RESERVED,
         'invalid peer name')
    return name


@contextmanager
def _fd(value):
    try:
        yield value
    finally:
        os.close(value)


def _identity(s):
    return s.st_dev,s.st_ino,s.st_mode,s.st_nlink,s.st_size,s.st_ctime_ns,s.st_mtime_ns


def _capture(directory,name,suffix,g,identities):
    _peer(name,suffix)
    g.pay('members')
    with _fd(os.open(name,os.O_PATH|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=directory)) as pin:
        before=os.fstat(pin)
        need(stat.S_ISREG(before.st_mode) and before.st_nlink==1,'not singly linked regular data')
        identity=(before.st_dev,before.st_ino)
        identities.check_identity(identity)
        n=before.st_size
        need(0<n<=g.cap['member'] and (suffix!=b'.song.json' or n<=g.cap['clock']),
             'member budget')
        g.pay('raw',n)
        with _fd(os.open('/proc/self/fd/%d' % pin,os.O_RDONLY|os.O_NONBLOCK|os.O_CLOEXEC)) as read:
            stamp=_identity(before)
            need(_identity(os.fstat(read))==stamp,'pinned member changed')
            body=os.read(read,n)
            need(len(body)==n and _identity(os.fstat(read))==stamp,'unstable member')
    need(body.isascii(),'non-ASCII member')
    return body,identity


class _Json:
    """Iterative structural census. Only one scalar and one capped stack live."""
    def __init__(self, data, gauge, clock=False):
        self.s = data
        self.g = gauge
        self.clock = clock
        self.i = 0
        self.frames=[]
        self.keys=None
        self.entries=0
        self.pieces=0

    def pay(self, stored):
        self.pieces+=1
        self.g.pay('visits')
        if self.clock:
            self.g.pay('clock_visits')
        if stored:
            self.entries+=1
            self.g.pay('json_spans')
            if self.clock:
                self.g.pay('clock_spans')

    def ws(self):
        while self.i<len(self.s) and self.s[self.i] in b' \t\r\n':
            self.i+=1

    def string(self, key=False):
        start=self.i+1; self.i=start
        logical=0
        while self.i<len(self.s):
            b=self.s[self.i];self.i+=1
            if b==34:
                return (start,self.i-1) if key else None
            if b==92:
                # The closed initial schema permits plain keys only, no alias
                # from escaped equivalents. String values use ASCII escapes.
                need(not key and self.i<len(self.s),'JSON escaped key or incomplete escape')
                esc=self.s[self.i];self.i+=1
                need(esc in b'"\\/bfnrt','JSON unsupported escape')
            need(b>=32,'JSON control byte')
            logical+=1
            need(logical<=(64 if self.clock and key else 96 if self.clock else 128 if key else 192),
                 'JSON string budget')
        raise Refusal('JSON unterminated string')

    def value(self):
        self.ws()
        need(self.i<len(self.s),'JSON missing value')
        self.pay(True)
        b=self.s[self.i]
        if b in (123,91):
            need(len(self.frames)<min(8,self.g.cap['depth']) if self.clock
                 else len(self.frames)<self.g.cap['depth'],'JSON depth')
            self.frames.append([b,0,0])
            self.i+=1
        elif b==34:
            self.string()
        elif b in b'tfn':
            lit={116:b'true',102:b'false',110:b'null'}[b]
            need(self.s.startswith(lit,self.i),'JSON literal')
            self.i+=len(lit)
        else:
            # Token extent is checked incrementally before extracting or
            # applying regex/integer conversion; never scan a huge regex token.
            start=self.i
            limit=16 if self.clock else 32
            while self.i<len(self.s) and self.s[self.i] in b'0123456789-+.Ee':
                need(self.i-start<limit,'JSON numeric extent')
                self.i+=1
            tok=self.s[start:self.i]
            need(bool(_NUM.fullmatch(tok)),'JSON numeric syntax')
            mant,sep,exp=tok.lower().partition(b'e')
            need(not sep or (not self.clock and abs(int(exp))<=38),'JSON exponent')
            need(not self.clock or tok!=b'-0','clock unsigned zero')
            del mant

    def punctuation(self, expected):
        self.ws()
        need(self.i<len(self.s) and self.s[self.i]==expected,'JSON delimiter')
        self.pay(False)
        self.i+=1

    def scan(self):
        with self.g.hold(_JSON_KEY_BYTES):
            self.keys=bytearray(_JSON_KEY_BYTES)
            try:
                self._scan()
            finally:
                self.keys=None

    def _scan(self):
        self.value()
        while self.frames:
            self.ws()
            need(self.i<len(self.s),'JSON unterminated container')
            frame=self.frames[-1]
            b,state,n=frame
            end=125 if b==123 else 93
            if state!=1 and self.s[self.i]==end:
                self.punctuation(end)
                self.frames.pop();continue
            if state==2:
                self.punctuation(44);frame[1]=1;continue
            need(n<(64 if self.clock else self.g.cap['json_spans']),'JSON container budget')
            frame[2]+=1;frame[1]=2
            if b==123:
                need(self.s[self.i]==34,'JSON expected key')
                self.pay(True)
                lo,hi=self.string(key=True)
                need(n<(64 if self.clock else 128),'JSON object key roster')
                own=(len(self.frames)-1)*128*_KEY_ROW.size
                key=self.s[lo:hi]  # bounded ≤128 byte comparison scratch
                for j in range(n):
                    self.g.pay('visits')
                    start,end=_KEY_ROW.unpack_from(self.keys,own+j*_KEY_ROW.size)
                    need(hi-lo!=end-start or not self.s.startswith(key,start,end),'JSON duplicate key')
                _KEY_ROW.pack_into(self.keys,own+n*_KEY_ROW.size,lo,hi)
                self.punctuation(58)
            self.value()
        self.ws()
        need(self.i==len(self.s),'JSON trailing content')


def _lines(raw,g):
    start=0
    while start<=len(raw):
        g.pay('lines')
        end=raw.find(b'\n',start,min(len(raw),start+g.cap['line']+1))
        if end<0:
            end=len(raw)
            need(end-start<=g.cap['line'],'physical line budget')
        # Only CR immediately before LF is a physical terminator.
        stop=end-1 if end<len(raw) and end>start and raw[end-1]==13 else end
        need(_PHYS.fullmatch(raw,start,stop),'physical ASCII line')
        # A single bounded slice and decoded token storage are live separately.
        yield raw[start:stop]
        if end==len(raw):
            return
        start=end+1


def _tokens(line,g):
    # Closed, ASCII subset shared by stock legacy/native lexical paths. Only
    # quote and backslash escapes; no mixed fragments or trailing tokens.
    p=0;limit=len(line)
    while p<limit:
        ch=line[p]
        if ch in (32,9):
            p+=1;continue
        if ch==35:
            return
        g.pay('graph_tokens');g.pay('visits')
        if ch==34:
            p+=1;start=p;n=0;escapes=0
            while p<limit and line[p]!=34:
                c=line[p];need(32<=c<127,'quoted control or non-ASCII')
                if c==92:
                    p+=1;need(p<limit and line[p] in (34,92),'unsupported graph escape')
                    escapes+=1
                n+=1;p+=1
            need(p<limit,'unterminated graph quote')
            if not escapes:
                token=line[start:p]
            else:
                # Allocate exactly once after counting. No prefix slice,
                # geometrically growing buffer or full immutable copy.
                token=bytearray(n)
                pos=start
                for j in range(n):
                    if line[pos]==92:pos+=1
                    token[j]=line[pos]
                    pos+=1
                need(pos==p,'graph token census drift')
            p+=1
            need(p==limit or line[p] in b' \t#','adjacent graph token')
            yield token,True
        else:
            start=p
            while p<limit and line[p] not in b' \t#':
                need(33<=line[p]<127 and line[p] not in (34,92),'invalid graph token')
                need(p-start<192,'plain token budget')
                p+=1
            need(p>start,'unexpected CR')
            yield line[start:p],False


def _line_parts(line,g):
    parts=[]
    for token in _tokens(line,g):
        need(len(parts)<16,'directive token budget')
        parts.append(token)
    return parts


def _scalar(value):
    need(bool(_UINT.fullmatch(value)), 'unsigned tick')
    return int(value)


class _Graph:
    """One finite packed graph arena/worker; no per-node Python maps."""
    def __init__(self,g):
        self.g=g
        self.buf=bytearray(_GRAPH_BYTES)
        self.n=0

    def row(self,i):
        return _NODE_ROW.unpack_from(self.buf,i*_NODE_ROW.size)

    def locate(self,name):
        prefix=name.ljust(64,b"\0")
        for i in range(self.n):
            self.g.pay('visits')
            at=i*_NODE_ROW.size
            if self.buf.startswith(prefix,at,at+64):return i
        return None

    def new(self,ident,op):
        need(self.n<128 and self.locate(ident) is None,'node roster')
        self.g.pay('nodes')
        i=self.n;self.n+=1
        _NODE_ROW.pack_into(self.buf,i*_NODE_ROW.size,ident,op,0,0)
        return i

    def mark_layout(self,i):
        ident,op,n,layout=self.row(i)
        need(not layout,'layout roster')
        _NODE_ROW.pack_into(self.buf,i*_NODE_ROW.size,ident,op,n,1)

    def fields(self,i):
        n=self.row(i)[2]
        at=128*_NODE_ROW.size+i*32*_FIELD_ROW.size
        for j in range(n):
            self.g.pay('visits')
            kind,key,val,port=_FIELD_ROW.unpack_from(self.buf,at+j*_FIELD_ROW.size)
            yield kind,key.rstrip(b"\0"),val.rstrip(b"\0"),port.rstrip(b"\0")

    def get(self,i,kind,key):
        for observed,k,v,p in self.fields(i):
            if observed==kind and k==key:return v,p
        raise Refusal('missing root field')

    def add(self,i,kind,key,value=b'',port=b''):
        ident,op,n,layout=self.row(i)
        need(n<32,'field roster')
        need(not any(old==kind and k==key for old,k,_,_ in self.fields(i)),
             'repeated parameter or edge')
        at=128*_NODE_ROW.size+(32*i+n)*_FIELD_ROW.size
        _FIELD_ROW.pack_into(self.buf,at,kind,key,value,port)
        _NODE_ROW.pack_into(self.buf,i*_NODE_ROW.size,ident,op,n+1,layout)

    def topology(self):
        # Marks have fixed 128-byte capacity accounted as graph scratch.
        # One iterative frame per node; no recursive walk or caller object.
        marks=bytearray(128)
        for i in range(self.n):
            self.g.pay('visits')
            if marks[i]:continue
            marks[i]=1;stack=[(i,self.fields(i))]
            while stack:
                self.g.pay('visits')  # debit prior to next()/pop()
                caller,edges=stack[-1]
                row=next(edges,None)
                if row is None:
                    marks[caller]=2;stack.pop();continue
                kind,_,name,_=row
                if kind!=1:continue
                peer=self.locate(name)
                need(peer is not None and marks[peer]!=1,'unknown or cyclic graph owner')
                if not marks[peer]:
                    marks[peer]=1;stack.append((peer,self.fields(peer)))


def _operators(raw,g,root,graph,projection=None):
    # Settings are lexical-only for leaves, never authority to run an
    # operator. Reuse a fixed 32x64 packed duplicate index.
    settings=bytearray(32*64);setting_count=0;head=0;cur=None
    for line in _lines(raw,g):
        parts=_line_parts(line,g)
        if not parts:continue
        kw,q=parts[0];need(not q,'quoted directive')
        if head<2:
            need(parts==([(b'nwgraph',False),(b'1',False)] if head==0 else
                         [(b'profile',False),(_PROFILE[0],False),(_PROFILE[1],False)]),
                 'declared graph header/profile')
            head+=1;continue
        if kw==b'node':
            need(3<=len(parts)<=5 and all(not quoted for _,quoted in parts),'node syntax')
            ident,op=parts[1][0],parts[2][0]
            need(_IDENT.fullmatch(ident) and len(op)<=128 and _OP.fullmatch(op),'node roster')
            attrs=frozenset(t for t,_ in parts[3:])
            need(len(attrs)==len(parts)-3,'repeated node attribute')
            if root:
                need(op.startswith(_PREFIX) and op.endswith(b'@1.0.0') and op[8:-6] in _ROOT
                     and attrs==frozenset((b'frequency=initialization',b'residency=logical')),
                     'unknown root operator or attrs')
            else:
                need(not op.startswith(_PREFIX),'nested composition')
                seen_attr=set()
                for attr in attrs:
                    k,sep,v=attr.partition(b'=')
                    need(sep and k not in seen_attr and
                         ((k==b'frequency' and v in (b'initialization',b'frame')) or
                          (k==b'residency' and v in (b'cpu',b'logical',b'gpu',b'gpu_resident'))),
                         'unknown leaf attribute')
                    seen_attr.add(k)
            cur=graph.new(ident,op)
            if projection is not None:
                projection.node(cur,op,attrs)
        elif kw==b'layout':
            need(len(parts)==4 and all(not q for _,q in parts),'layout syntax')
            ident,x,y=(p[0] for p in parts[1:])
            need(_IDENT.fullmatch(ident) and _LAYOUT.fullmatch(x) and _LAYOUT.fullmatch(y),'layout syntax')
            i=graph.locate(ident);need(i is not None,'layout roster')
            graph.mark_layout(i);cur=None
        elif kw==b'setting':
            need(not root and len(parts)==3 and all(not q for _,q in parts),'setting syntax')
            k,v=(p[0] for p in parts[1:])
            need(_IDENT.fullmatch(k) and len(v)<=192 and setting_count<32,'setting roster')
            padded=k.ljust(64,b"\0")
            for j in range(setting_count):
                g.pay('visits')
                need(not settings.startswith(padded,64*j,64*j+64),'setting roster')
            settings[64*setting_count:64*(setting_count+1)]=padded
            setting_count+=1;cur=None
            if projection is not None:
                projection.setting(k,v)
        else:
            need(cur is not None and kw in (b'param',b'input') and len(parts)>=3 and not parts[1][1],
                 'unexpected graph directive')
            op=graph.row(cur)[1].rstrip(b"\0");k=parts[1][0]
            need(_IDENT.fullmatch(k),'field roster')
            kind=int(kw==b'input')
            if root:
                need(k in _ROOT[op[8:-6]][kind],'root authority schema')
            if kind:
                need(len(parts)==3 and not parts[2][1],'edge syntax')
                ident,sep,port=parts[2][0].partition(b'.')
                need(sep and _IDENT.fullmatch(ident) and _IDENT.fullmatch(port),'edge roster')
                g.pay('inputs');graph.add(cur,kind,k,ident,port)
            elif root:
                need(len(parts)==3 and len(parts[2][0])<=192,'root parameter shape')
                graph.add(cur,kind,k,bytes(parts[2][0]))
            else:
                family,_,version=op.partition(b'@')
                admitted=version.endswith(b'.0.0') and k in _JSON.get((family,int(version.partition(b'.')[0])),())
                if admitted:
                    need(len(parts)==3 and parts[2][1] and parts[2][0][:1] in (b'{',b'['),
                         'expected typed JSON field')
                    _Json(parts[2][0],g).scan()
                else:
                    need(all(len(v)<=192 and not v.lstrip().startswith((b'{',b'[')) for v,_ in parts[2:]),
                         'unsupported structured parameter')
                window_value=projection.duration(op,k,parts) if projection is not None else b''
                graph.add(cur,kind,k,window_value)
        del parts
    need(head==2 and graph.n,'empty graph')
    graph.topology()


class Cue(NamedTuple):
    name: bytes
    label: bytes
    start: int
    end: int
    local_start: int
    local_end: int


class Receipt(NamedTuple):
    status: str
    members: tuple
    cues: tuple
    timeline_end: int
    declared_score_sha256: str
    ledger: tuple


def _scope(graph,root_name,g):
    # Fixed authority index: six counts and one index per singleton.
    kinds=tuple(_ROOT)
    authority=bytearray(12)
    for i in range(graph.n):
        g.pay('visits')
        _,op,n,_=graph.row(i)
        kind=op.rstrip(b"\0")[8:-6]
        wanted=_ROOT[kind]
        need(n==len(wanted[0])+len(wanted[1]),'root authority schema')
        need(all(p==b'out' for k,_,_,p in graph.fields(i) if k),'root authority port')
        k=kinds.index(kind)
        authority[k]+=1;authority[k+6]=i
    def owner(kind):
        k=kinds.index(kind)
        need(authority[k]==1,'root owner counts')
        return authority[k+6]
    def edge(i,key):
        name,_=graph.get(i,1,key)
        j=graph.locate(name)
        need(j is not None,'root owner edge')
        return j
    def param(i,key):
        return graph.get(i,0,key)[0]

    whole=owner(b'compose');clock=owner(b'clock');title=owner(b'title_begin')
    score=owner(b'score');begin=owner(b'clip_begin')
    for key,i in ((b'clock',clock),(b'titles',title),(b'score',score)):
        need(edge(whole,key)==i,'root owner edge')
    need(tuple(_scalar(param(clock,k)) for k in (b'rate',b'width',b'height'))==(48000,1920,1080),
         'clock canvas')
    source=_peer(param(score,b'source'),b'.song.json')
    declared=param(score,b'sha256')
    need(_LOWERHEX.fullmatch(declared),'score hash spelling')
    count=authority[kinds.index(b'clip')]
    need(1<=count<=64,'root owner counts')
    seen=bytearray(128)
    roster=bytearray(64*_CUE_ROW.size)
    at=edge(whole,b'clips');n=0
    while at!=begin:
        g.pay('visits')
        need(graph.row(at)[1].rstrip(b"\0")==b'nw.film.clip@1.0.0' and not seen[at] and n<count,
             'root clip chain')
        seen[at]=1
        label=param(at,b'label');name=_peer(param(at,b'production'),b'.nwgraph')
        need(name!=root_name and 0<len(label)<=96 and all(32<=v<127 for v in label),
             'clip ownership or label')
        for previous in range(n):
            g.pay('visits')
            at_label=previous*_CUE_ROW.size+112
            need(not roster.startswith(label.ljust(96,b"\0"),at_label,at_label+96),'clip ownership or label')
        duration,offset=_scalar(param(at,b'duration')),_scalar(param(at,b'local_start'))
        need(1<=duration<=END_MAX and offset<=END_MAX-duration,'global clock extent')
        _CUE_ROW.pack_into(roster,n*_CUE_ROW.size,name,label,duration,offset)
        n+=1;at=edge(at,b'previous')
    need(n==count,'disconnected clip')
    cursor=0
    for i in range(n-1,-1,-1):
        g.pay('visits')
        duration,_=_TICKS.unpack_from(roster,i*_CUE_ROW.size+112+96)
        need(duration<=END_MAX-cursor,'global clock extent')
        cursor+=duration
    return roster,n,source,declared,cursor


def _clock(raw,g,duration):
    _Json(raw,g,clock=True).scan()
    need(duration>=24,'clock note beyond timeline')
    decoded=json.loads(raw)
    expected=dict(_CLOCK,duration_ticks=duration)
    work=[(decoded,expected)]
    while work:
        g.pay('visits');a,b=work.pop()
        need(type(a) is type(b),'clock scalar type')
        if type(b) is dict:
            need(a.keys()==b.keys(),'clock field authority')
            work.extend((a[k],b[k]) for k in b)
        elif type(b) is list:
            need(len(a)==len(b),'clock sequence extent')
            work.extend(zip(a,b))
        else:
            need(a==b,'not the closed silent clock')


class _Members:
    """Fixed names/identity/classification ledger; one bounded raw ref array."""
    def __init__(self,g):
        self.g=g
        self.buf=bytearray(_MEMBER_BYTES)
        self.refs=[None]*64
        self.n=0

    def _row(self,index):
        return _MEMBER_ROW.unpack_from(self.buf,index*_MEMBER_ROW.size)

    def locate(self,name):
        wanted=name.ljust(112,b"\0")
        for i in range(self.n):
            self.g.pay('visits')
            at=i*_MEMBER_ROW.size
            if self.buf.startswith(wanted,at,at+112):return i
        return None

    def check_identity(self,ids):
        need(all(0<=v<=0xffffffffffffffff for v in ids),'invalid filesystem identity')
        for i in range(self.n):
            self.g.pay('visits')
            need(self._row(i)[1:3]!=ids,'aliased peer object')

    def add(self,name,raw,ids,kind):
        need(self.n<64,'member owner count')
        _MEMBER_ROW.pack_into(self.buf,self.n*_MEMBER_ROW.size,name,*ids,kind)
        self.refs[self.n]=raw;self.n+=1

    def receipts(self):
        for i in range(self.n):
            self.g.pay('visits')
            name,_,_,kind=self._row(i);raw=self.refs[i]
            yield (name.rstrip(b"\0"),len(raw),hashlib.sha256(raw).hexdigest(),
                   ('root-structural','leaf-lexical-unsupported','silent-marker-declaration',
                    'rpt7-declaration-owner')[kind])


def _make_receipt(g,captured,roster,n,end,digest):
    cues=[None]*n;cursor=0
    for i in range(n-1,-1,-1):
        g.pay('visits')
        name,label,duration,offset=_CUE_ROW.unpack_from(roster,i*_CUE_ROW.size)
        cues[n-1-i]=Cue(name.rstrip(b"\0"),label.rstrip(b"\0"),cursor,cursor+duration,offset,offset+duration)
        cursor+=duration
    need(cursor==end,'receipt timeline drift')
    members=[None]*captured.n
    for i,member in enumerate(captured.receipts()):
        members[i]=member
    return Receipt('source-window-pending',tuple(members),tuple(cues),end,digest.decode('ascii'),
                   tuple(g.used.items()))


def _run(fd,root,g,windows=False):
    if windows:
        # Internal closed adapter: no caller-supplied producer or mutable plan.
        import nw06_catalog_windows as window_mode
    else:
        window_mode=None
    with g.hold(_CAPTURE_BYTES+_ROOT_LIVE+(window_mode._STORED if windows else 0)):
        captured=_Members(g)
        owned=window_mode._Windows() if windows else None
        with _fd(os.dup(fd)) as owner:
            need(stat.S_ISDIR(os.fstat(owner).st_mode),'not pinned directory')
            raw,ids=_capture(owner,root,b'.nwgraph',g,captured)
            with g.hold(_GRAPH_BYTES+_GRAPH_SCRATCH+_ROOT_SCRATCH):
                graph=_Graph(g)
                _operators(raw,g,True,graph)
                roster,n,score,digest,end=_scope(graph,root,g)
                del graph
            captured.add(root,raw,ids,0)
            for i in range(n-1,-1,-1):
                g.pay('visits')
                at=i*_CUE_ROW.size
                name=bytes(memoryview(roster)[at:at+112]).rstrip(b"\0")
                member=captured.locate(name)
                if member is None:
                    raw,ids=_capture(owner,name,b'.nwgraph',g,captured)
                    with g.hold(_GRAPH_BYTES+_GRAPH_SCRATCH+(window_mode._LEAF_BYTES if windows else 0)):
                        graph=_Graph(g)
                        projection=window_mode._Leaf() if windows else None
                        _operators(raw,g,False,graph,projection)
                        member=captured.n
                        if owned is not None:
                            owned.save(member,projection.window(graph))
                        del graph,projection
                    captured.add(name,raw,ids,3 if windows else 1)
                if owned is not None:
                    length,offset=_TICKS.unpack_from(roster,at+112+96)
                    owned.check(member,offset,length)
                del name
            raw,ids=_capture(owner,score,b'.song.json',g,captured)
            _clock(raw,g,end)
            captured.add(score,raw,ids,2)
        # No sealed strings are copied or hashes materialized yet. Reserve
        # exact fixed-width upper backing while the input roster is still live.
        output=_RECEIPT_CORE+n*_RECEIPT_CUE+captured.n*_RECEIPT_MEMBER
        if windows:
            output+=window_mode._RESULT_CORE+n*window_mode._RESULT_ROW
        g.pay('receipt',output)
        with g.hold(output):
            base=_make_receipt(g,captured,roster,n,end,digest)
            return owned.freeze(base,captured,g) if owned is not None else base


def census(directory_fd, root, *, test_limits=None):
    """Pinned-dirfd-only G2a entry, no stock parse or external writes."""
    return _entry(directory_fd,root,test_limits,windows=False)


def _entry(directory_fd,root,test_limits,*,windows):
    need(type(directory_fd) is int and directory_fd>=0 and hasattr(os,'O_PATH'),
         'trusted Linux directory required')
    root=_peer(root,b'.nwgraph')
    g=_Gauge(test_limits)
    signal=None
    try:
        return _run(directory_fd,root,g,windows)
    except Refusal as e:
        reason=e.args[0]
    except Exception:
        reason='snapshot refused'
    except KeyboardInterrupt:
        signal=KeyboardInterrupt
    except GeneratorExit:
        signal=GeneratorExit
    except SystemExit as exc:
        signal=SystemExit
        code=exc.code if type(exc.code) is int or exc.code is None else 1
    except BaseException:
        reason='snapshot cancelled'
    # Prevent an error traceback from retaining private copied data.
    if signal is SystemExit:raise SystemExit(code) from None
    if signal is not None:raise signal() from None
    raise Refusal(reason) from None
