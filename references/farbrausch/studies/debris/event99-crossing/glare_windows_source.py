"""Private Debris disjoint Glare schedule proof. Never construct an output Film.

This study is not imported by the graph/compiler, export, package or player.
The ordinary parser must remain able to refuse the reserved V2 directive.
"""
from hashlib import sha256
from pathlib import Path
import re
import struct

import film_glare_wire as glare
import nw03_compiler as compiler
import nw13_audio
import nw20_composition as composition
import nw20_whole_film as whole
import nwp_package as nwp

KEY = 'glare_windows'
DIRECTIVE = '  param glare_windows "'
MAX_UINT = 0xFFFFFFFF
OPEN = r'{\"version\":2,\"owner\":'
CONTROLS = (r',\"pass\":31,\"flags\":0,\"threshold\":', r',\"tint\":[',
            r'],\"radii_f32\":[', r'],\"gains_f32\":[', r'],\"smooth_f32\":',
            r',\"intervals\":[')
CLOSE = ']}"'
# No counted tokens exceed ten decimal characters. Every pair is [a,b].
FIXED = len(DIRECTIVE) + len(OPEN) + sum(map(len, CONTROLS)) + len(CLOSE) + 10+3+3*3+2+4*10+2+10
ROOT_HEADER = re.compile(r'node ([a-z][a-z0-9_]{0,63}) nw\.film\.compose@2\.0\.0 frequency=initialization residency=logical')
HISTORICAL = (10441,128,(160,224,255),(1008981772,1000593160),(1068498944,1068498944),1061158912)


def require(ok, message):
    if not ok:
        raise ValueError(f'{KEY}: {message}')


def limit(count):
    return FIXED+24*count-1


def physical(text):
    """Find one canonical reserved line by offsets; do not copy any value."""
    found = None
    old = False
    start = 0
    prev = (0,0)
    while start <= len(text):
        lf = text.find('\n',start)
        end = len(text) if lf < 0 else lf
        p = compiler.glare_directive_key(text,start,end)
        # The diagnostic input must also be unambiguous in the native graph
        # syntax, even though no native reader is allowed to accept V2.
        q = compiler.glare_directive_key(text,start,end,native_parameters=True)
        if KEY in (p,q):
            require(found is None and not old,'duplicate or mixed V1/V2 directive')
            require(p==q==KEY and text.startswith(DIRECTIVE,start,end),'noncanonical reserved directive')
            require(end-start<=limit(nwp.MAX_RECORD_COUNT),'physical V2 line exceeds the record bound')
            owner = ROOT_HEADER.fullmatch(text,*prev)
            require(owner is not None,'reserved directive must immediately follow the canonical compose@2 root header')
            found = (start,end,owner[1])
        elif glare.KEY in (p,q):
            require(found is None,'duplicate or mixed V1/V2 directive')
            old = True
        if lf < 0:
            break
        prev = (start,end)
        start = lf+1
    require(found is not None,'exactly one canonical V2 directive is required')
    return found


class Cursor:
    def __init__(self,text,i,end):
        self.text,self.i,self.end = text,i,end

    def take(self,literal):
        if self.text.startswith(literal,self.i,self.end):
            self.i += len(literal)
            return True
        return False

    def expect(self,literal):
        require(self.take(literal),'expected closed canonical schema')

    def uint(self,high=MAX_UINT):
        start = self.i
        value = 0
        while self.i<self.end:
            c = self.text[self.i]
            if not '0'<=c<='9':
                break
            require(self.i-start<10,'numeric width exceeds ten ASCII digits')
            require(self.i==start or self.text[start]!='0','noncanonical leading zero')
            value = value*10+ord(c)-48
            require(value<=high,'numeric value outside the closed type')
            self.i += 1
        require(self.i>start,'expected an ASCII unsigned integer')
        return value


def payload(text,start,end,count,*,materialize=False):
    """First pass validates the entire grammar/count without any value collection."""
    require(end-start<=limit(count),'physical V2 line exceeds connected clip capacity')
    c = Cursor(text,start,end)
    c.expect(DIRECTIVE+OPEN); owner=c.uint(glare.TICKS)
    c.expect(CONTROLS[0]); threshold=c.uint(254)
    c.expect(CONTROLS[1]); r=c.uint(255); c.expect(','); g=c.uint(255); c.expect(','); b=c.uint(255)
    c.expect(CONTROLS[2]); r0=c.uint(); c.expect(','); r1=c.uint()
    c.expect(CONTROLS[3]); g0=c.uint(); c.expect(','); g1=c.uint()
    c.expect(CONTROLS[4]); smooth=c.uint()
    c.expect(CONTROLS[5]); prior=-1; n=0
    windows = [] if materialize else None
    while True:
        require(n<count,'too many windows for connected clips')
        c.expect('['); begin=c.uint(glare.TICKS); c.expect(','); stop=c.uint(glare.TICKS); c.expect(']')
        require(prior<begin<stop,'windows must be separated, increasing and half-open')
        if materialize:
            windows.append((begin,stop))
        n+=1;prior=stop
        if not c.take(','):
            break
    c.expect(CLOSE)
    require(c.i==end and n>=2,'two or more windows and no extra payload required')
    if materialize:
        controls=(owner,threshold,(r,g,b),(r0,r1),(g0,g1),smooth)
        require(controls==HISTORICAL,'recipe differs from the independently pinned source owner/controls')
        # Use the stock V1 finite control admission without parsing legacy JSON
        # or manufacturing a new schema/parameter. Only scalars already vetted
        # after lexical closure are represented as this short local check.
        values=struct.unpack('<5f',struct.pack('<5I',r0,r1,g0,g1,smooth))
        for value,lo,hi in zip(values,(2**-16,2**-16,0,0,0),(.125,.125,4,4,1),strict=True):
            glare._number(value,lo,hi)
        return tuple(windows)


def primary(document,root):
    """Use stock typed clip closure, plus private exact no-coda SDF schedule."""
    end = composition.release_sample_end(document)
    node_id,output=root.inputs['clips']; used=set(); rows=[]; pos=end
    while document.nodes[node_id].operator_id==composition.PREFIX+'clip':
        require(output=='out','clip must consume the typed out port')
        require(len(rows)<nwp.MAX_RECORD_COUNT,'primary record limit exceeded')
        n=document.nodes[node_id]
        duration=int(composition._param(n,'duration'))
        offset=int(composition._param(n,'local_start'))
        name=composition._param(n,'production')
        rows.append((pos-duration,pos,offset,node_id,name))
        used.add(node_id); pos-=duration
        node_id,output=n.inputs['previous']
    require(pos==0 and rows and output=='out','primary clock is not closed')
    used.add(node_id)
    node_id,output=root.inputs['titles']
    while document.nodes[node_id].operator_id==composition.PREFIX+'title':
        require(node_id not in used and output=='out','unexpected or repeated title input')
        used.add(node_id)
        node_id,output=document.nodes[node_id].inputs['previous']
    require(output=='out' and document.nodes[node_id].operator_id==composition.PREFIX+'title_begin','title lane is not an allowed non-observer lane')
    used.add(node_id)
    used.update((root.node_id,root.inputs['score'][0],root.inputs['clock'][0]))
    require(set(document.nodes)==used,'disconnected or unsupported composition node')
    return rows[::-1],end


def selected_reader(folder,name,duration):
    data=composition._file(folder,name,'.nwgraph',max_bytes=nwp.MAX_SECTION_BYTES)
    child,errors=compiler.parse_graph_text(data.decode(),source_name=name,_defer_source_admission=True)
    require(child is not None and not errors and not composition.is_composition(child),'invalid saved non-nested child')
    present=[n for n in child.nodes.values() if n.operator_id=='nw.render.present']
    require(len(present)==1 and present[0].inputs.get('image',('',None))[1]=='image','missing exact Present ownership')
    render=child.nodes[present[0].inputs['image'][0]]
    require(render.operator_id=='nw.render.film','reserved V2 selection is restricted to SDF film cues')
    # The stock source-only admission never emits/lower packages. Feed it the
    # same immutable bytes we just classified; do not reread from disk.
    _,_,end,proof=composition._linked_graph(lambda *unused:data,name,*composition.CANVAS)
    require(end==duration,'reserved V2 selection must own a complete saved child')
    return proof['graph']


def source_proof(path,text):
    """Validate one held authored graph; return receipt data, never graph/Film."""
    start,end,owner=physical(text)
    neutral = text[:start]+text[end:]
    document,errors=compiler.parse_graph_text(neutral,source_name=str(path),_defer_source_admission=True)
    require(document is not None and not errors,'neutral graph fails stock structural parsing')
    roots=[n for n in document.nodes.values() if n.operator_id==composition.PREFIX+'compose']
    require(len(roots)==1 and roots[0].node_id==owner and roots[0].version=='2.0.0','exact canonical root does not match the typed graph')
    cues,score_end=primary(document,roots[0])
    capacity=min(len(cues),nwp.MAX_RECORD_COUNT)
    payload(text,start,end,capacity)
    windows=payload(text,start,end,capacity,materialize=True)
    require(not whole.uses_reference_lowering(document),'reference lowering cannot acquire the reserved recipe')
    selected=[]; cursor=0
    for start_tick,end_tick in windows:
        require(end_tick<=score_end,'window exceeds the connected score clock')
        while cursor<len(cues) and cues[cursor][0]<start_tick:
            cursor+=1
        require(cursor<len(cues) and cues[cursor][0]==start_tick,'window does not begin on a complete cue boundary')
        progress=start_tick
        while progress<end_tick:
            begin,stop,offset,node,name=cues[cursor]
            require(begin==progress and stop<=end_tick and offset==0,'window bisects a cue or selects a child crop')
            require(name.endswith('.nwgraph'),'non-saved owner cannot receive the source proof')
            selected.append((begin,stop,node,name))
            progress=stop;cursor+=1
        require(progress==end_tick,'window does not end at a cue boundary')
    folder=composition._source_folder(document)
    score=document.nodes[roots[0].inputs['score'][0]]
    name=composition._param(score,'source')
    held=composition._file(folder,name,'.song.json',max_bytes=nwp.MAX_SECTION_BYTES)
    song=composition._json(held)
    require(song.get('format')=='nw13.instrument-sequence' and song.get('tick_rate_hz')==48000
            and song.get('duration_ticks')==score_end,'exact score clock metadata differs from the connected cue lane')
    compiled=nw13_audio.compile_to_nwas(song,max_encoded_bytes=nwp.MAX_SECTION_BYTES)
    require(sha256(compiled).hexdigest()==composition._param(score,'sha256'),'exact score identity differs from held author input')
    picked=[dict(begin=x,end=y,node=node,source=name,sha256=selected_reader(folder,name,y-x))
            for x,y,node,name in selected]
    return dict(graph_sha256=sha256(text.encode()).hexdigest(),reserved_span_sha256=sha256(text[start:end].encode('ascii')).hexdigest(),
                selected=picked,windows=windows,primary_cue_count=len(cues),score_end=score_end,
                score_sha256=sha256(compiled).hexdigest(),output='source schedule receipt only')
