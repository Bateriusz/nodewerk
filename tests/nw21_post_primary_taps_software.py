"""Opt-in sparse tap control using real generated source and exact NWP scene data."""
from __future__ import annotations

import argparse
import ctypes as C
from functools import cache
from hashlib import sha256
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from nw17_film_software import LlvmPipe,SSBO,UBO,U,Z,P,I
import nw21_post_split_probe as post
import nw21_post_primary_taps as tap


def run(dxc,assets,work):
    gl=LlvmPipe()
    raw=(assets/"the_cube.nwp").read_bytes()
    package=post.nwp.decode_package(raw,allow_dev=True)
    film=post.composition.read(post.compiler.load_graph(post.composition.GRAPH))
    output=gl.buffer(SSBO,2,bytes(16*post.PIXELS))
    prepared=gl.buffer(SSBO,3,bytes(next(r.size_bytes for r in package.resources if r.resource_id==7)))
    clock=gl.buffer(UBO,0,bytes(16))

    def bind(kind,b):
        gl.gl("glBindBuffer",None,U,U)(kind,b.value)

    def read(buffer,offset,words):
        result=C.create_string_buffer(4*words)
        bind(SSBO,buffer)
        gl.gl("glGetBufferSubData",None,U,Z,Z,P)(SSBO,offset,len(result),result)
        return struct.unpack("<"+"I"*words,result.raw)

    @cache
    def shader(source,entry):
        source=post.one(source,"Buffer<uint> sceneWords : register(t0);",
                        "StructuredBuffer<uint> sceneWords : register(t0);")
        dims="uint count;sceneWords.GetDimensions(count);"
        assert source.count(dims)==2
        source=source.replace(dims,"uint count,stride;sceneWords.GetDimensions(count,stride);")
        path=work/(sha256(source.encode()).hexdigest()[:20]+"-"+entry+".hlsl")
        path.write_text(source,encoding="utf-8",newline="\n")
        blob=path.with_suffix(".spv")
        subprocess.run([dxc,"-T","cs_6_0","-E",entry,"-HV","2021","-Ges","-WX","-O2",
            "-spirv","-fvk-use-gl-layout","-fvk-t-shift","1","0","-fvk-u-shift","2","0",
            "-Fo",str(blob),str(path)],check=True)
        return gl.shader(blob,entry)

    def cue_test(cue):
        packed,scratch,src,frame=post.program(film,cue)
        receipt=post.check_schedule(package,cue,packed,scratch,frame)
        meta=tap.inventory(cue,receipt)
        source=src[0].hlsl
        trace,shade=post.sources(source)
        variants=tap.variants(cue,source)
        table=gl.buffer(SSBO,1,packed)
        set_clock=C.create_string_buffer(struct.pack("<4I",cue.tick-cue.begin,0,0,0))
        bind(UBO,clock)
        gl.gl("glBufferSubData",None,U,Z,Z,P)(UBO,0,16,set_clock)
        points=[y*3840+x for x,y,*_ in tap.WITNESSES[cue.key]]
        assert all(i<3840*136 for i in points)

        def render(*parts,roles=(),packet=False,tier=0):
            gl.dispatch(shader(source,"FilmPrepare"),(1,1,1))
            gl.dispatch(shader(source,"FilmRefit"),(3,1,1))
            bind(SSBO,prepared)
            poison=C.byref(U(0xa5a5a5a5))
            gl.gl("glClearBufferSubData",None,U,U,Z,Z,U,U,P)(
                SSBO,0x8236,meta["begin"],meta["end"]-meta["begin"],0x8D94,0x1405,poison)
            for part in parts:
                gl.dispatch(shader(part,"CSMain"),(480,17,1))
            images=[]
            captures={}
            for j,i in enumerate(points):
                words=read(output,16*i,4)+read(prepared,368+12*i,3)
                if packet:
                    words+=read(prepared,368+12*post.PIXELS+4*i,1)
                images.append(words)
                for role in range(3):
                    start=meta["begin"]+(j*3+role)*tap.BYTES
                    record=read(prepared,start,tap.WORDS)
                    if role not in roles:
                        assert record==(0xa5a5a5a5,)*tap.WORDS,(cue.key,"unexpected tap",j,role)
                        continue
                    x,y,*_=tap.WITNESSES[cue.key][j]
                    assert record[:8]==(tap.MAGIC,1,role,j,x,y,1,tier),(cue.key,"header",j,role,record[:8])
                    assert not any(record[len(tap.FIELDS):]),(cue.key,"reserved words",j,role)
                    captures[j,role]=record
            return tuple(images),captures

        key=cue.key
        fused,_=render(source)
        split,_=render(trace,shade)
        emitted,_=render(trace,packet=True)
        fused_tap,ft=render(variants[key+"-fused-tap"][cue.primary],roles=(0,))
        split_tap,st=render(variants[key+"-split-tap"][cue.primary],
                           variants[key+"-split-tap"][1],roles=(1,2))
        emitted_tap,pt=render(variants[key+"-split-tap"][cue.primary],roles=(1,),packet=True)
        allowed=fused==fused_tap and split==split_tap and emitted==emitted_tap and all(
            pt[j,1]==st[j,1] for j in range(len(points)))
        result={"fused":fused,"split":split,"inputs_preserve":allowed,
                "tapped_fused":fused_tap,"tapped_split":split_tap,"packet_preserved":emitted==emitted_tap}
        if allowed:
            views=[]
            for j,packet in enumerate(emitted):
                producer,consumer=st[j,1],st[j,2]
                as_packet=lambda w:w[14:17]+w[11:12]+w[17:20]+w[10:11]
                assert as_packet(producer)==packet==as_packet(consumer)
                views.append((ft[j,0][8:20],producer[8:20],consumer[8:20]))
            result["hit_records"]=views
            if key=="post-aa":
                ar,fa=render(variants[key+"-fused-arith"][cue.primary],roles=(0,),tier=1)
                sr,sa=render(trace,variants[key+"-split-arith"][1],roles=(2,),tier=1)
                result.update(arithmetic_preserves=ar==fused and sr==split,tapped_arithmetic=(ar,sr))
                if result["arithmetic_preserves"]:
                    assert fa[0,0][tap.FIELDS.index("final_r")]==fused[0][0]
                    assert sa[0,2][tap.FIELDS.index("final_r")]==split[0][0]
                    result["red_terms"]=[fa[0,0][35:len(tap.FIELDS)],sa[0,2][35:len(tap.FIELDS)]]
        gl.gl("glDeleteBuffers",None,I,P)(1,C.byref(table))
        print(cue.key,json.dumps(result,separators=(",",":")),flush=True)
        return result

    return {cue.key:cue_test(cue) for cue in post.CUES}


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dxc",required=True,type=Path)
    p.add_argument("--assets",required=True,type=Path)
    p.add_argument("--json",type=Path)
    a=p.parse_args()
    with tempfile.TemporaryDirectory(prefix="nw21-tap-control-") as scratch:
        results=run(str(a.dxc.resolve()),a.assets,Path(scratch))
    if a.json:
        a.json.write_text(json.dumps(results,indent=2)+"\n",encoding="utf-8",newline="\n")
    if not all(v["inputs_preserve"] for v in results.values()):
        raise SystemExit("input instrumentation altered a selected software witness")
