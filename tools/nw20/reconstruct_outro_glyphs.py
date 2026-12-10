#!/usr/bin/env python3
"""Rebuild the authored outro glyph subset, without any ambient font install."""
from argparse import ArgumentParser
from base64 import b64decode, b64encode
from hashlib import sha1, sha256
import json
from pathlib import Path
import struct
import zlib

ROOT = Path(__file__).resolve().parents[2]
PIN = "8c8f82c2ae01133370e649bbc05916e7aceecadd"
HEIGHT = 128
BASELINE = 103
# Actual opaque/antialiased glyph-column extents in the original caption.
MAIN = {"a": (3, 36), "t": (41, 64), "h": (131, 164), "e": (172, 205),
        "i": (328, 340), "m": (348, 403)}
EXTRA = {
    "w": ("txt_gr_.wz4tex", "42f5e6325b4e864107f79873d9b6c9e289e3231b", (0, 39, 46, 82),
          "82d5b61b5d15d89731acf70e3f9e840251c4657a3597b8fd6f9abe47e863b14a"),
    "r": ("txt_gr_0.wz4tex", "cf7ad0ae25b52e8bbb5e7bc6e228e61164ed25be", (45, 49, 71, 103), "2da6602e0ab1c3053507ecf464c38c6ec5b527d5da4e64eae14715d8384e6605"),
    "o": ("txt_gr_0.wz4tex", "cf7ad0ae25b52e8bbb5e7bc6e228e61164ed25be", (368, 49, 401, 104), "2d0099e7b06a0d5fe44db1d4fa28b91a68502433ded790aabf0f2f7553643fe6"),
}


def crop(raw, stride, rect):
    left, top, right, bottom = rect
    return b"".join(raw[y*stride+left:y*stride+right] for y in range(top,bottom))


def read_extras(directory):
    result = {}
    for char, (name, oid, rect, _) in EXTRA.items():
        raw = (directory/name).read_bytes()
        if sha1(b"blob " + str(len(raw)).encode() + b"\x00" + raw).hexdigest() != oid:
            raise ValueError(f"not the pinned original texture: {name}")
        w,h = struct.unpack_from("<II",raw,28)
        if 64+w*h>len(raw) or rect[2]>w or rect[3]>h:
            raise ValueError(f"broken original texture extent: {name}")
        result[char] = {"source":name,"rect":list(rect),"extent":[rect[2]-rect[0],rect[3]-rect[1]],
                        "mask":b64encode(crop(raw[64:64+w*h],w,rect)).decode("ascii")}
    return result


def layer(data, index):
    obj = data[index]
    return obj, zlib.decompress(b64decode(obj["mask"],validate=True))


def half(raw, w, h):
    # Box filter at the exact 2:1 raster em ratio (including a partial edge).
    return bytes((sum(raw[yy*w+xx] for yy in range(y,min(y+2,h))
                     for xx in range(x,min(x+2,w)))+2)//4
                 for y in range(0,h,2) for x in range(0,w,2))


def linear(raw, width, height, output_width, output_height):
    def taps(out, src, dst):
        scale=2*dst
        sample=max(0,min((src-1)*scale,(2*out+1)*src-dst))
        x,n=divmod(sample,scale)
        return x,min(x+1,src-1),scale-n,n
    out=bytearray()
    budget=4*output_width*output_height
    for y in range(output_height):
        a,b,v,q=taps(y,height,output_height)
        for x in range(output_width):
            c,d,s,t=taps(x,width,output_width)
            n=v*(raw[a*width+c]*s+raw[a*width+d]*t)+q*(raw[b*width+c]*s+raw[b*width+d]*t)
            out.append((n+budget//2)//budget)
    return out


def polygon(width, points):
    """Deterministic integer 8x8 coverage for reconstructed bitmap strokes."""
    points=[(x*16,y*16) for x,y in points]
    rows=bytearray(width*HEIGHT)
    for y in range(HEIGHT):
        for x in range(width):
            samples=0
            for yy in range(y*16+1,y*16+16,2):
                for xx in range(x*16+1,x*16+16,2):
                    parity=False
                    for (a,b),(c,d) in zip(points,points[1:]+points[:1],strict=True):
                        if b>d: a,b,c,d=c,d,a,b
                        if b<=yy<d and (xx-a)*(d-b)<(c-a)*(yy-b):
                            parity=not parity
                    samples+=parity
            rows[y*width+x]=(samples*255+32)//64
    return rows


def extend_nw21(original, subset):
    """Extend the existing bitmap subset for 4K RTX Remake (2026)."""
    rows=original["layers"]
    caption, ref=next(layer(rows,i) for i,a in enumerate(rows) if a["id"]=="c_txt_cr5")
    zeroline, digits=next(layer(rows,i) for i,a in enumerate(rows) if a["id"]=="c_txt_062")
    if (caption["extent"]!=[1024,128] or zeroline["extent"]!=[2048,256]
            or subset.get("reference_mask_sha256")!=sha256(ref).hexdigest()):
        raise ValueError("unexpected NW-21 source bitmap geometry or identity")
    result=dict(subset["glyphs"])

    def put(char,width,pixels,source):
        if char in result or len(pixels)!=width*HEIGHT or not any(pixels):
            raise ValueError(f"invalid or repeated NW-21 glyph {char}")
        result[char]={"extent":[width,HEIGHT],"mask":b64encode(zlib.compress(pixels,9)).decode("ascii"),
                      "source":source}

    for char,(a,b) in (("T",(88,125)),("2",(826,859))):
        put(char,b-a,crop(ref,1024,(a,0,b,128)),
            f"{caption['source']}: x [{a},{b}), native 128px raster")
    # The last title uses two letter Os in '2OO9'. Use the actual 0 and 6
    # from the 'fr-062' bitmap, at the same native 2:1 em ratio as 'k'.
    for char,(a,b) in (("0",(213,286)),("6",(302,367))):
        put(char,(b-a+1)//2,half(crop(digits,2048,(a,0,b,256)),b-a,256),
            f"{zeroline['source']}: x [{a},{b}), 2:1 raster reduction")

    def strokes(width,*paths):
        masks=[polygon(width,pts) for pts in paths]
        return bytearray(map(max,zip(*masks,strict=True)))

    # Reconstruct only forms absent from this bitmap subset. Keep the
    # observed cap line y=27, baseline y=103 and approximately 10px stems.
    four=strokes(44,((24,27),(35,27),(11,81),(1,81)),
                   ((1,78),(43,78),(43,88),(1,88)),
                   ((26,52),(36,52),(36,103),(26,103)))
    put("4",44,four,"reconstructed open 4: original digit baseline, matched diagonal and 10px stems")
    k=strokes(45,((8,63),(32,27),(43,27),(16,70)),
                ((10,62),(17,54),(45,103),(33,103)))
    left_stem=crop(ref,1024,(539,0,550,128))
    for y in range(HEIGHT):
        for x in range(11):
            k[y*45+x]=max(k[y*45+x],left_stem[y*11+x])
    put("K",45,k,"reconstructed K: original M stem, matched capital diagonals")
    x=strokes(44,((0,27),(11,27),(44,103),(33,103)),
                ((33,27),(44,27),(11,103),(0,103)))
    put("X",44,x,"reconstructed X: original capital height and matched diagonals")
    lp=polygon(22,((18,27),(22,33),(17,39),(12,48),(9,59),(8,70),(9,81),
                   (12,92),(17,102),(22,110),(18,116),(12,110),(7,102),
                   (3,92),(1,82),(0,70),(1,58),(3,48),(7,39),(12,32)))
    put("(",22,lp,"reconstructed left parenthesis: original cap line, curved punctuation stroke")
    rp=b"".join(lp[i:i+22][::-1] for i in range(0,len(lp),22))
    put(")",22,rp,"right parenthesis mirrored from the authored left parenthesis")
    return {**subset,"glyphs":result}


def reconstruct(original, extras):
    rows=original["layers"]
    caption, ref=next(layer(rows,i) for i,a in enumerate(rows) if a["id"]=="c_txt_cr5")
    kb, kb_data=next(layer(rows,i) for i,a in enumerate(rows) if a["id"]=="c_txt_cr3")
    if caption["extent"]!=[1024,128] or kb["extent"]!=[256,256]:
        raise ValueError("unexpected original font raster dimensions")
    result={}
    def put(char, width, pixels, source):
        if len(pixels)!=width*HEIGHT or not any(pixels): raise ValueError(f"invalid glyph {char}")
        result[char]={"extent":[width,HEIGHT],"mask":b64encode(zlib.compress(pixels,9)).decode("ascii"),
                      "source":source}
    for char,(a,b) in MAIN.items():
        put(char,b-a,crop(ref,1024,(a,0,b,128)),f"{caption['source']}: x [{a},{b}), native 128px raster")
    for char,(a,b) in (("k",(9,85)),("d",(95,160))):
        picked=crop(kb_data,256,(a,0,b,256))
        if char=="d":
            width=b-a
            picked=b"".join(picked[i:i+width][::-1] for i in range(0,len(picked),width))
        note="; source b mirrored to author d" if char=="d" else ""
        put(char,(b-a+1)//2,half(picked,b-a,256),f"{kb['source']}: x [{a},{b}), 2:1 raster reduction{note}")
    for char, (filename,oid,rect,check) in EXTRA.items():
        item=extras[char]
        if item["source"]!=filename or item["rect"]!=list(rect): raise ValueError(f"wrong crop for {char}")
        w,h=rect[2]-rect[0],rect[3]-rect[1]
        pixels=b64decode(item["mask"],validate=True)
        if item["extent"]!=[w,h] or len(pixels)!=w*h or (check and sha256(pixels).hexdigest()!=check):
            raise ValueError(f"wrong original pixels for {char}")
        y=rect[1]
        note="native 128px scale"
        if char=="w":
            w,h2=(w*54+h//2)//h,54
            pixels=linear(pixels,rect[2]-rect[0],h,w,h2)
            y,h=BASELINE-h2,h2
            note="normalized 43px source x-height to 54px, shared baseline"
        put(char,w,bytes(y*w)+pixels+bytes((HEIGHT-y-h)*w),f"{filename} ({oid}) crop {rect}; {note}")
    # Capitals N/R are not present in the released bitmap sources. Reuse M's
    # actual two stems, O's intact bowl arcs, and source-width diagonal strokes.
    left_stem=crop(ref,1024,(539,0,550,128))
    right_stem=crop(ref,1024,(577,0,588,128))
    def paint(dst,stride,x,y,src,width):
        for row in range(len(src)//width):
            for col in range(width):
                k=(y+row)*stride+x+col
                dst[k]=max(dst[k],src[row*width+col])
    cap_width=44
    n=polygon(cap_width,[(4,27),(13,27),(40,103),(31,103)])
    paint(n,cap_width,0,0,left_stem,11);paint(n,cap_width,cap_width-11,0,right_stem,11)
    put("N",cap_width,n,"reconstructed N: original M stems and matched 10px diagonal")
    r=polygon(cap_width,[(15,59),(26,59),(43,103),(32,103)])
    # The source O provides both corners; eliminate its central straight span
    # instead of compressing the stroke thickness in the vertical direction.
    paint(r,cap_width,0,27,crop(ref,1024,(867,27,904,46)),37)
    paint(r,cap_width,0,46,crop(ref,1024,(867,85,904,104)),37)
    paint(r,cap_width,0,0,left_stem,11)
    put("R",cap_width,r,"reconstructed R: original M stem, original O bowl arcs and matched diagonal")
    base = {"format":"nw20.outro-glyphs","version":1,"reference_layer":caption["id"],
            "reference_mask_sha256":sha256(ref).hexdigest(),"tracking":6,"space":16,
            "attribution":"Farbrausch, fr-062: the cube (CC BY-SA 3.0); mirrored and reconstructed glyph adaptations by Nodewerk",
            "pinned_source":PIN,"glyphs":result}
    return extend_nw21(original,base)


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    source=p.add_mutually_exclusive_group(required=True)
    source.add_argument("--reference-dir",type=Path,help="pinned fr_public altona_wz4/demos/the_cube directory")
    source.add_argument("--source-crops",type=Path,help="captured pinned source crop receipt instead of full textures")
    p.add_argument("--output",type=Path,required=True)
    args=p.parse_args()
    extra=read_extras(args.reference_dir) if args.reference_dir else json.loads(args.source_crops.read_bytes())
    main=json.loads((ROOT/"productions/nw20/title-layers.json").read_bytes())
    args.output.write_text(json.dumps(reconstruct(main,extra),sort_keys=True,indent=2)+"\n",encoding="utf-8",newline="\n")
