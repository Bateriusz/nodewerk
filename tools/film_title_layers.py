"""Editable normalized title layers; immutable authored procedural glyphs.

The 5×7 cells below are original nodewerk marks, with no external font or
image/texture dependency. Pixel membership is exact integer math at the
original raster pixel centers. Text never participates in scene depth.
"""
from dataclasses import dataclass
import re


# Seven 5-bit rows for each lower-case letter, digit and supported mark.
_ROWS = {
    "a": (0,0,14,1,15,17,15), "b": (16,16,30,17,17,17,30),
    "c": (0,0,15,16,16,16,15), "d": (1,1,15,17,17,17,15),
    "e": (0,0,14,17,31,16,15), "f": (7,8,30,8,8,8,8),
    "g": (0,0,15,17,15,1,14), "h": (16,16,30,17,17,17,17),
    "i": (4,0,12,4,4,4,14), "j": (2,0,6,2,2,18,12),
    "k": (16,16,18,20,24,20,18), "l": (12,4,4,4,4,4,14),
    "m": (0,0,26,21,21,21,21), "n": (0,0,30,17,17,17,17),
    "o": (0,0,14,17,17,17,14), "p": (0,0,30,17,30,16,16),
    "q": (0,0,15,17,15,1,1), "r": (0,0,22,25,16,16,16),
    "s": (0,0,15,16,14,1,30), "t": (8,8,30,8,8,8,7),
    "u": (0,0,17,17,17,17,15), "v": (0,0,17,17,17,10,4),
    "w": (0,0,17,17,21,21,10), "x": (0,0,17,10,4,10,17),
    "y": (0,0,17,17,15,1,14), "z": (0,0,31,2,4,8,31),
    "0": (14,17,19,21,25,17,14), "1": (4,12,4,4,4,4,14),
    "2": (14,17,1,2,4,8,31), "3": (30,1,1,14,1,1,30),
    "4": (2,6,10,18,31,2,2), "5": (31,16,16,30,1,1,30),
    "6": (7,8,16,30,17,17,14), "7": (31,1,2,4,8,8,8),
    "8": (14,17,17,14,17,17,14), "9": (14,17,17,15,1,2,28),
    " ": (0,0,0,0,0,0,0), "-": (0,0,0,14,0,0,0),
    ":": (0,0,4,4,0,4,4), ".": (0,0,0,0,0,4,4),
    "/": (1,1,2,4,8,16,16), "+": (0,4,4,31,4,4,0),
    "&": (12,18,20,8,21,18,13),
}
GLYPHS = {ch:sum(row << (5*i) for i,row in enumerate(rows)) for ch,rows in _ROWS.items()}
UNIT = 1 << 16
# Worst du*columns expression must remain representable at every raster
# size. This is a uint32 wire/math condition, not an artistic length policy.
MAX_COLUMNS = (2**32-1)//(UNIT-1)
_FIELDS = {"id","text","rect","color","start_tick","end_tick","fade_in_ticks","fade_out_ticks"}


@dataclass(frozen=True)
class Layer:
    id: str
    glyphs: tuple[int,...]
    rect: tuple[int,int,int,int]
    color: tuple[float,float,float,float]
    start: int
    end: int
    fade_in: int
    fade_out: int

    @property
    def columns(self):
        return 6*len(self.glyphs)-1

    def gain(self,tick):
        if not self.start <= tick < self.end:
            return 0.
        alpha = min(1.,(tick-self.start)/self.fade_in if self.fade_in else 1.,
                    (self.end-tick)/self.fade_out if self.fade_out else 1.)
        return alpha*self.color[3]


def _units(values, length, label):
    if (not isinstance(values,list) or len(values)!=length or any(
            type(x) not in (int,float) or not 0<=x<=1 for x in values)):
        raise ValueError(f"title layer {label} must have {length} finite components in [0,1]")
    return tuple(values)


def authored(effects):
    return effects.get("title_layers", []) != [] or "scene_fade" in effects


def require_vendor_compatible(effects):
    if authored(effects):
        raise ValueError("DLSS/DLAA film inputs do not support display-space title layers or scene_fade")


def parse(value, duration, *, work_limit, static_limit):
    if not isinstance(value,list):
        raise ValueError("title_layers must be an ordered array")
    if value and 16+64*len(value)>work_limit:
        raise ValueError("display title layers exceed the per-pixel iteration budget")
    static_bytes=0
    result=[]
    seen=set()
    for row in value:
        if not isinstance(row,dict) or set(row)!=_FIELDS:
            raise ValueError("title layer requires explicit id, text, rectangle, color, interval and fades")
        name=row["id"]
        if not isinstance(name,str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}",name) or name in seen:
            raise ValueError("title layer has an invalid or duplicate id")
        seen.add(name)
        content=row["text"]
        if (not isinstance(content,str) or not 1<=6*len(content)-1<=MAX_COLUMNS or not content.strip()
                or set(content)-GLYPHS.keys()):
            raise ValueError("title layer text must use supported lowercase procedural glyphs")
        static_bytes+=8*len(content)
        if static_bytes>static_limit:
            raise ValueError("display title constants exceed the immutable scene-data budget")
        a,b,fade_in,fade_out=(row[k] for k in ("start_tick","end_tick","fade_in_ticks","fade_out_ticks"))
        if any(type(x) is not int for x in (a,b,fade_in,fade_out)) or not (
                0<=a<b<=duration and fade_in>=0 and fade_out>=0 and fade_in+fade_out<=b-a):
            raise ValueError("title layer timing or fades leave the bounded presentation interval")
        rect=tuple(round(x*UNIT) for x in _units(row["rect"],4,"rectangle"))
        left,top,right,bottom=rect
        if not(left<right and top<bottom):
            raise ValueError("title layer rectangle must have positive Q16 width and height")
        color=_units(row["color"],4,"RGBA")
        result.append(Layer(name,tuple(GLYPHS[ch] for ch in content),rect,color,a,b,fade_in,fade_out))
    return tuple(result)


def parse_scene_fade(value,duration):
    if not isinstance(value,dict) or set(value)!={"start_tick","end_tick"}:
        raise ValueError("scene_fade requires explicit start_tick and end_tick")
    a,b=value["start_tick"],value["end_tick"]
    if type(a) is not int or type(b) is not int or not 0<=a<b<=duration:
        raise ValueError("scene_fade is outside the bounded presentation interval")
    return a,b


def fade_scene(image,tick,window):
    if window is None or tick<=window[0]:
        return
    start,end=window
    gain=max(0,end-tick)/(end-start)
    for i in range(0,len(image),4):
        image[i]*=gain
        image[i+1]*=gain
        image[i+2]*=gain


def composite(layers, tick, width, height, image, region):
    """Apply authored order after tone at exact full-raster pixel centers."""
    if not layers:
        return
    x0,y0,x1,y1=region
    ux=tuple((x*UNIT+UNIT//2)//width for x in range(x0,x1))
    uy=tuple((y*UNIT+UNIT//2)//height for y in range(y0,y1))
    for layer in layers:
        gain=layer.gain(tick)
        if not gain:
            continue
        l,t,r,b=layer.rect
        cols=layer.columns
        cx=[(i,(u-l)*cols//(r-l)) for i,u in enumerate(ux) if l<=u<r]
        for y,v in enumerate(uy):
            if not t<=v<b:
                continue
            row=(v-t)*7//(b-t)
            for x,column in cx:
                glyph,cell=divmod(column,6)
                if cell==5 or not layer.glyphs[glyph] & (1 << (row*5+4-cell)):
                    continue
                at=4*(y*(x1-x0)+x)
                for c in range(3):
                    image[at+c]+=(layer.color[c]-image[at+c])*gain


def emit(layers, literal):
    if not layers:
        return ""
    lines=[]
    for i,layer in enumerate(layers):
        words=",".join(f"uint2({g&0xffffffff}u,{g>>32}u)" for g in layer.glyphs)
        lines.append(f"static const uint2 filmTitle{i}[{len(layer.glyphs)}]={{ {words} }};")
    lines.append("float3 filmTitlePixel(float3 rgb,uint2 p,uint t){"
                 "uint2 uv=(p*65536u+32768u)/uint2(FRAME_WIDTH,FRAME_HEIGHT);")
    for i,layer in enumerate(layers):
        l,top,r,b=layer.rect
        denom0,denom1=r-l,b-top
        fade=f"float minAlpha={literal(layer.color[3])};"
        if layer.fade_in:
            fade=f"float minAlpha=saturate(float(t-{layer.start}u)/{literal(layer.fade_in)});"
        elif layer.fade_out:
            fade="float minAlpha=1.0;"
        if layer.fade_out:
            fade+=f"minAlpha=min(minAlpha,float({layer.end}u-t)/{literal(layer.fade_out)});"
        if layer.fade_in or layer.fade_out:
            fade+=f"minAlpha*={literal(layer.color[3])};"
        lines.append(f"if(t>={layer.start}u && t<{layer.end}u && uv.x>={l}u && uv.x<{r}u"
                     f" && uv.y>={top}u && uv.y<{b}u){{"
                     f"uint c=(uv.x-{l}u)*{layer.columns}u/{denom0}u, x=c%6u;"
                     f"if(x!=5u){{uint bit=((uv.y-{top}u)*7u/{denom1}u)*5u+4u-x;"
                     f"uint2 mask=filmTitle{i}[c/6u];"
                     f"if((((bit<32u?mask.x:mask.y)>>(bit&31u))&1u)!=0u){{"
                     f"{fade} rgb=lerp(rgb,{literal(layer.color[:3])},minAlpha);}}}}}}")
    lines.append("return rgb;}")
    return "\n".join(lines)
