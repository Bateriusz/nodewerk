"""Closed global display Glare recipe and ownership constants."""
from dataclasses import dataclass
from decimal import Decimal
import json
import struct


KEY = "glare"
TYPE = "film_glare_v1"
RESOURCE = 9
PARAMETER = "nw.buffer.init.9"
MAGIC = 0x31414c47  # GLA1
HEADER = struct.Struct("<10I5f")
TICKS = 0xfffffffe
WORK_WIDTH, WORK_HEIGHT = 512, 256
WORK_BYTES = 4*WORK_WIDTH*WORK_HEIGHT
STAGES = ("FilmGlareGrab","FilmGlareDownsample","FilmGlareThreshold","FilmGlareX0",
          "FilmGlareY0","FilmGlareX1","FilmGlareY1","FilmGlareComposite")
PREFIX_COMMANDS = 8
FRAME_COMMANDS = PREFIX_COMMANDS+len(STAGES)*2-1


def _fail(reason):
    raise ValueError(f"{KEY}: {reason}")


def _integer(value,lo,hi):
    if type(value) is not int or not lo<=value<=hi:
        _fail(f"expected an integer in [{lo}, {hi}]")
    return value


def _number(value,lo,hi):
    # Compare against bounded endpoints before the binary32 conversion.
    if type(value) not in (int,float,Decimal) or not lo<=value<=hi:
        _fail(f"expected finite binary32 control in [{lo}, {hi}]")
    rounded=struct.unpack("<f",struct.pack("<f",float(value)))[0]
    if value and abs(rounded)<2**-126:
        _fail("nonzero control must survive binary32 storage and execution")
    return rounded or 0.


@dataclass(frozen=True)
class Glare:
    owner: int
    begin: int
    end: int
    threshold: int
    tint: tuple
    radii: tuple
    gains: tuple
    smooth: float

    def active_in(self,begin,end):
        return begin<self.end and end>self.begin

    def wire(self):
        tint=sum(channel<<(8*i) for i,channel in enumerate(self.tint))
        return HEADER.pack(MAGIC,1,self.owner,31,0,self.begin,self.end,self.threshold,tint,0,
                           *self.radii,*self.gains,self.smooth)


def _pairs(rows):
    value=dict(rows)
    if len(value)!=len(rows):
        _fail("duplicate authored JSON member")
    return value


def _array(raw,length,label):
    if type(raw) is not list or len(raw)!=length:
        _fail(f"{label} requires {length} ordered components")
    return raw


def parse(source):
    raw=json.loads(source,object_pairs_hook=_pairs,parse_float=Decimal,
                   parse_constant=lambda name:_fail(f"nonfinite constant {name}"))
    if type(raw) is not dict or raw.keys()!=set("version owner pass flags interval threshold tint radii gains smooth".split()):
        _fail("expected the closed source Glare recipe")
    _integer(raw["version"],1,1)
    _integer(raw["pass"],31,31)
    _integer(raw["flags"],0,0)
    owner=_integer(raw["owner"],1,TICKS)
    begin,end=(_integer(x,0,TICKS) for x in _array(raw["interval"],2,"interval"))
    if not begin<end:
        _fail("interval must be half-open and nonempty")
    return Glare(owner,begin,end,_integer(raw["threshold"],0,254),
                 tuple(_integer(x,0,255) for x in _array(raw["tint"],3,"tint")),
                 tuple(_number(x,2**-16,.125) for x in _array(raw["radii"],2,"radii")),
                 tuple(_number(x,0,4) for x in _array(raw["gains"],2,"gains")),_number(raw["smooth"],0,1))


def read(data):
    if len(data)!=HEADER.size:
        return None
    magic,version,owner,order,flags,begin,end,threshold,tint,reserved,r0,r1,g0,g1,smooth=HEADER.unpack(data)
    if ((magic,version,order,flags,reserved)!=(MAGIC,1,31,0,0) or not 0<owner<=TICKS
            or not 0<=begin<end<=TICKS or threshold>254 or tint>0xffffff
            or any(not 2**-16<=r<=.125 for r in (r0,r1))
            or any(not 0<=g<=4 or 0<g<2**-126 for g in (g0,g1))
            or not 0<=smooth<=1 or 0<smooth<2**-126):
        return None
    return Glare(owner,begin,end,threshold,tuple((tint>>(8*i))&255 for i in range(3)),(r0,r1),(g0,g1),smooth)


def scratch_bytes(width,height):
    return 4*width*height+2*WORK_BYTES


def groups(index,width,height):
    if index not in (0,len(STAGES)-1):
        width,height=WORK_WIDTH,WORK_HEIGHT
    return (width+7)//8,(height+7)//8,1
