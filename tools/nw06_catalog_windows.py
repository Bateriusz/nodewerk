"""Opt-in declared RPT7 timeline witness. No stock/producer/G1 imports.

Shapes below are the intentionally narrow Common RPT7 Render11 alternative,
pinned against #413 e2bbd7ae (raster contract a019085a, scene 255fbc33,
raster 052e366d). Recipe contents remain lexical, not a scene/geometry proof.
"""
import re
import struct
from typing import NamedTuple

import nw06_catalog_ingress as _ingress

_PRESENT=b'nw.render.present@1.0.0'
_RENDER=b'nw.render.raster_passes@11.0.0'
_DURATION=re.compile(rb'[1-9][0-9]{0,9}\Z')
_U32=struct.Struct('<I')
_DIM=struct.Struct('<II')
_ROW=struct.Struct('<IIIHH')  # end, authored width/height, Present and Render indices
_STORED=64*_ROW.size
# leaf mode owns 128 roles, one pair of settings, 128 reached bits and
# an iterative 128-entry traversal queue, each precharged before allocation.
_LEAF_BYTES=128+8+128+128
_RESULT_CORE=512
_RESULT_ROW=7*8+9*_ingress._PTR

# role, frequency, residency, exact param field names (recipe values are
# opaque apart from the two declared clocks and bounded JSON lexical census).
def _node(role, freq, place, params=b''):
    return role,b'frequency='+freq,b'residency='+place,frozenset(params.split())

_OPS = {
    _PRESENT:_node(1,b'frame',b'gpu'),
    _RENDER:_node(2,b'frame',b'gpu',b'duration_ticks content_aspect draw_groups rgb_filter screen_layers'),
    b'nw.camera.tracked@4.0.0':_node(3,b'frame',b'cpu',b'recipe'),
    b'nw.residency.generate_mesh@1.0.0':_node(4,b'initialization',b'gpu'),
    **{b'nw.mesh.indexed_cage@'+v:_node(5,b'initialization',b'logical',b'recipe')
       for v in (b'2.0.0',b'3.0.0')},
    b'nw.material.raster_pass@3.0.0':_node(6,b'frame',b'cpu',
        b'coordinates uv_scale uv_rotation uv_translation diffuse ambient emissive blend depth cull '
        b'specular specular_power specular_mode normal_mode light_mask'),
    b'nw.residency.generate_texture@1.0.0':_node(7,b'initialization',b'gpu'),
    **{b'nw.texture.layered@'+v:_node(8,b'initialization',b'logical',b'recipe')
       for v in (b'1.0.0',b'2.0.0',b'3.0.0',b'4.0.0')},
    b'nw.residency.generate_instances@1.0.0':_node(9,b'initialization',b'gpu'),
    b'nw.scene.affine@7.0.0':_node(10,b'initialization',b'cpu',b'transforms'),
    b'nw.scene.repeated_affine@2.0.0':_node(11,b'initialization',b'cpu',b'recipe'),
    b'nw.light.point@3.0.0':_node(12,b'frame',b'cpu',
       b'position diffuse ambient range amplitude attenuation specular mask'),
    b'nw.light.directional@4.0.0':_node(12,b'frame',b'cpu',
       b'direction color ambient amplitude specular mask'),
}
# Render dense lane maxima/owner roles, in pinned stock order.
_LANES=((b'mesh_',4,4),(b'material_',4,6),(b'scene_',8,9),(b'light_',4,12))
_DENSE={prefix+str(i).encode('ascii'):(lane,i,target)
        for lane,(prefix,count,target) in enumerate(_LANES) for i in range(count)}
_FIXED={1:({b'image':(2,b'image')},()),
        3:({},()),
        4:({b'mesh':(5,b'out')},()),
        5:({},()),
        6:({b'texture':(7,b'out')},(b'previous',)),
        7:({b'texture':(8,b'out')},()),
        8:({},()),
        9:({b'scene':(10,b'out')},()),
        10:({},(b'bank',b'parent')),
        11:({},()),
        12:({},())}
_OPTIONAL={(6,b'previous'):(6,b'out'),(10,b'bank'):(11,b'out'),(10,b'parent'):(10,b'out')}
_SETTINGS={b'api':b'd3d12', b'deterministic':b'true', b'feature_level':b'12_0', b'nw06_frames_in_flight':b'2',
           b'frequency_policy':b'strict', b'nw06_ticks_per_second':b'48000',
           b'optimization':b'O2', b'quantization_bits':b'0', b'quantization_policy':b'none',
           b'quantization_step':b'0', b'shader_blob_policy':b'stable', b'shader_model':b'6_0'}
_NUM_SETTINGS={b'nw06_frame_step_numerator':0xffffffff,
               b'nw06_frame_step_denominator':0xffffffff}


def _uint(token, limit):
    _ingress.need(type(token) is bytes and _DURATION.fullmatch(token),'noncanonical window scalar')
    value=int(token)
    _ingress.need(value<=limit,'window scalar range')
    return value


class _Leaf:
    """Owned by ingress during one and only one sealed lexer walk."""
    def __init__(self):
        self.roles=bytearray(128)
        self.canvas=bytearray(8)

    def node(self, index, op, attrs):
        info=_OPS.get(op)
        _ingress.need(info is not None, 'unsupported window leaf operator')
        role,frequency,residency,_=info
        _ingress.need(len(attrs)==2 and frequency in attrs and residency in attrs,
                      'unsupported window leaf attributes')
        self.roles[index]=role

    def setting(self, key, value):
        if key in (b'nw06_output_width',b'nw06_output_height'):
            i=0 if key==b'nw06_output_width' else 4
            _U32.pack_into(self.canvas,i,_uint(value,8192))
        elif key in _NUM_SETTINGS:
            _uint(value,_NUM_SETTINGS[key])
        else:
            _ingress.need(_SETTINGS.get(key)==value,'unsupported window leaf setting')

    def duration(self, op, key, tokens):
        if op!=_RENDER or key!=b'duration_ticks':
            return b''
        _ingress.need(len(tokens)==3 and not tokens[2][1],'noncanonical window scalar')
        value=tokens[2][0]
        _uint(value,_ingress.END_MAX)
        return value

    def window(self, graph):
        """One typed declaration per leaf, before ingress releases its arena."""
        g=graph.g
        width,height=_DIM.unpack_from(self.canvas)
        _ingress.need((width,height)==(1920,1080),'window authored FHD pair required')
        present=render=None
        for i in range(graph.n):
            g.pay('visits')
            role=self.roles[i]
            if role==1:
                _ingress.need(present is None,'window Present ownership')
                present=i
            if role==2:
                _ingress.need(render is None,'window Render11 ownership')
                render=i
        _ingress.need(present is not None and render is not None,'window Present/Render11 required')
        pending=bytearray(128);seen=bytearray(128)
        count=1;seen[present]=1;pending[0]=present
        index=0;duration=None
        while index<count:
            g.pay('visits')
            i=pending[index];index+=1
            role=self.roles[i]
            params=_OPS[graph.row(i)[1].rstrip(b'\0')][3]
            required,optional=_FIXED.get(role,({},()))
            ps=ins=0
            lanes=[0,0,0,0]
            camera=False;lights=0
            for kind,key,value,out in graph.fields(i):
                g.pay('visits')
                if not kind:
                    _ingress.need(key in params,'unsupported window leaf param')
                    ps+=1
                    if i==render and key==b'duration_ticks':
                        duration=_uint(value,_ingress.END_MAX)
                    continue
                target=graph.locate(value)
                _ingress.need(target is not None,'window producer missing')
                actual=self.roles[target]
                if role==2:
                    if key==b'camera':
                        _ingress.need(actual==3 and out==b'out','window camera owner')
                        camera=True
                    else:
                        rule=_DENSE.get(key)
                        _ingress.need(rule is not None,'window render port')
                        lane,slot,want=rule
                        _ingress.need(actual==want and out==b'out','window render owner')
                        lanes[lane]|=1<<slot
                        if lane==3:
                            _ingress.need(not lights&(1<<target),'duplicate window light')
                            lights|=1<<target
                else:
                    if key in required:
                        want=required[key];ins+=1
                    else:
                        _ingress.need(key in optional,'window producer port')
                        want=_OPTIONAL[role,key]
                    _ingress.need((actual,out)==want,'window producer type/port')
                    if role==6 and key==b'previous':
                        _ingress.need(not any(k==1 and p==b'previous' for k,p,_,_ in graph.fields(target)),
                                      'window material chain exceeds two')
                if not seen[target]:
                    _ingress.need(count<graph.n,'window traversal cap')
                    seen[target]=1
                    pending[count]=target
                    count+=1
            _ingress.need(ps==len(params),'window missing params')
            if role==2:
                _ingress.need(camera and all(m and (m&(m+1))==0 for m in lanes)
                              and lanes[0]==lanes[1],'window render ownership')
            else:
                _ingress.need(ins==len(required),'window missing ports')
        _ingress.need(count==graph.n and duration is not None,'window unowned graph node')
        return duration,width,height,present,render


class Window(NamedTuple):
    cue_ordinal: int
    member_ordinal: int
    source_end: int
    authored_width: int
    authored_height: int
    present_row: int
    render_row: int


class Declaration(NamedTuple):
    status: str
    members: tuple
    cues: tuple
    timeline_end: int
    declared_score_sha256: str
    ledger: tuple
    windows: tuple


class _Windows:
    """Owned for entire capture/freeze; no API accepts a caller's duration."""
    def __init__(self):
        self.rows=bytearray(_STORED)

    def save(self, member, spec):
        _ROW.pack_into(self.rows,member*_ROW.size,*spec)

    def check(self, member, offset, duration):
        end,_,_,_,_=_ROW.unpack_from(self.rows,member*_ROW.size)
        _ingress.need(end>0 and offset<=end and duration<=end-offset,'declared source window overrun')

    def freeze(self, receipt, captured, gauge):
        rows=[None]*len(receipt.cues)
        for i in range(len(receipt.cues)):
            gauge.pay('visits')
            cue=receipt.cues[i]
            member=captured.locate(cue.name)
            _ingress.need(member is not None,'window receipt owner')
            self.check(member,cue.local_start,cue.local_end-cue.local_start)
            rows[i]=Window(i,member,*_ROW.unpack_from(self.rows,member*_ROW.size))
        return Declaration('rpt7-declared-window-checked', receipt.members,receipt.cues,
                           receipt.timeline_end,receipt.declared_score_sha256,
                           tuple(gauge.used.items()),tuple(rows))


def check_declared(directory_fd, root, *, test_limits=None):
    """Explicit, isolated window witness; unsupported means refusal, not fallback."""
    return _ingress._entry(directory_fd,root,test_limits,windows=True)
