"""Opt-in real shader check of the Cube title pass; no physical GPU or Windows claim.

Use the same DXC as the ordinary exports in PACKAGES/1080p, 1440p, 2160p.
The embedded DXIL is compared to DXC's output for this exact shader. Mesa
llvmpipe executes a GL storage-buffer translation of the same shader math
over an initialized camera-color substitute, not a rendered Cube scene.
"""
from __future__ import annotations

import argparse
import ctypes as C
import functools
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from nw17_film_software import I, P, SSBO, U, UBO, Z, LlvmPipe  # noqa: E402
import nw03_compiler as compiler  # noqa: E402
import nw20_whole_film as whole  # noqa: E402
import nwp_package as nwp  # noqa: E402

BEFORE, DURING = 9_956_593, 10_121_165
BASE = (.125, .25, .375, 1.)
PACKED_BASE = struct.pack("<4f", *BASE)


def run(dxc: Path, packages: Path, work: Path) -> None:
    context = LlvmPipe()  # refuses any non-software renderer
    gl = context.gl
    pin = compiler.load_pinned_dxc_version(ROOT)

    @functools.cache
    def program(extent: tuple[int, int]) -> int:
        generated = whole.overlay_shader(extent)
        stem = work / f"overlay-{extent[0]}"
        software = stem.with_suffix(".hlsl")
        spv = stem.with_suffix(".spv")
        # Vulkan/GL use a storage-buffer view of the same typed uint words.
        # Neither the dimensions, mask, row address nor alpha math changes.
        source = generated.hlsl
        declaration = "Buffer<uint> titleAtlas : register(t0);"
        dimensions = "uint words; titleAtlas.GetDimensions(words);"
        assert source.count(declaration) == source.count(dimensions) == 1
        source = source.replace(declaration, "Structured" + declaration).replace(
            dimensions, "uint words, wordStride; titleAtlas.GetDimensions(words, wordStride);",
        )
        software.write_text(source, encoding="utf-8", newline="\n")
        subprocess.run(
            [str(dxc), "-E", generated.entry_point, "-T", generated.target,
             "-HV", "2021", "-Ges", "-WX", "-O2", "-spirv", "-fvk-use-gl-layout",
             "-fvk-t-shift", "1", "0", "-fvk-u-shift", "2", "0", "-Fo", str(spv), str(software)],
            check=True,
        )
        return context.shader(spv, generated.entry_point)

    for profile, extent in whole.RENDER_PROFILES.items():
        width, height = extent
        model = nwp.decode_package((packages / profile / "the_cube.nwp").read_bytes(), allow_dev=True)
        atlas, = (p.value for p in model.parameters if p.type == "film_overlay_v1")
        assert whole.ATLAS_HEADER.unpack_from(atlas)[:7] == (
            whole.ATLAS_MAGIC, 9, 10_368_023, 10_368_023, 9, width, height,
        )
        rows = [whole.ATLAS_TITLE.unpack_from(atlas,28+40*i) for i in range(9)]
        for begin,end,x,y,w,h,offset,fade_in,fade_out,_ in rows[-2:]:
            assert BEFORE < begin and fade_in < (DURING-begin)/(end-begin) < fade_out
            assert w*h and offset*4+w*h <= len(atlas)

        comp, = (s for s in model.shaders if s.entry_point == "FilmCompose")
        generated = whole.overlay_shader(extent)
        dxil = compiler.compile_generated_shader(
            generated,work/f"native-{profile}.dxil",dxc_executable=dxc,
            optimization="O2",pinned_dxc_version=pin,allow_unpinned_dxc=True,
        )
        assert dxil["blob"] == comp.blob, f"{profile}: different compositor in exported package"

        params = context.buffer(UBO,0,bytes(16))
        atlas_buffer = context.buffer(SSBO,1,atlas)
        output = context.buffer(SSBO,2,PACKED_BASE*(width*height))

        def dispatch(render: int, tick: int) -> None:
            gl("glBindBuffer",None,U,U)(SSBO,output.value)
            gl("glClearBufferData",None,U,U,U,U,P)(SSBO,0x8814,0x1908,0x1406,
                                                   (C.c_float*4)(*BASE))
            gl("glBindBuffer",None,U,U)(UBO,params.value)
            gl("glBufferSubData",None,U,Z,Z,P)(UBO,0,4,C.byref(U(tick)))
            context.dispatch(render,(width//8,height//8,1))

        def validate(tick: int, *, legacy_rejects: bool = False) -> tuple[int,int]:
            # Texture padding means earlier title rectangles can overlap the
            # footer bounds. Model every active row in atlas order, including
            # any such overlap, rather than assuming a disjoint background.
            active=[]
            if not legacy_rejects:
                for index,(begin,end,x,y,w,h,offset,fi,fo,_flags) in enumerate(rows):
                    if begin<=tick<end:
                        u=(tick-begin)/(end-begin)
                        v=u/fi if u<fi else (1-u)/(1-fo) if u>fo else 1.
                        a=int(255*v*v*(3-2*v)+.5)/255
                        active.append((index,x,y,w,h,offset,a))
            seen=[]
            gl("glBindBuffer",None,U,U)(SSBO,output.value)
            for index in (7,8):
                _,_,x,y,w,h,*_=rows[index]
                count=0
                line=C.create_string_buffer(16*w)
                for dy in range(h):
                    py=y+dy
                    line_layers=[r for r in active if r[2]<=py<r[2]+r[4]]
                    gl("glGetBufferSubData",None,U,Z,Z,P)(SSBO,16*(py*width+x),16*w,line)
                    for dx,rgba in enumerate(struct.iter_unpack("<4f",line.raw)):
                        px=x+dx
                        transmission=1.
                        witness=False
                        for layer,lx,ly,lw,_lh,offset,a in line_layers:
                            if lx<=px<lx+lw:
                                coverage=a*atlas[4*offset+(py-ly)*lw+px-lx]/255
                                witness|=layer==index and coverage==1 and transmission>0
                                transmission*=1-coverage
                        expected=(*(1-(1-v)*transmission for v in BASE[:3]),1.)
                        assert all(abs(a-b)<2e-6 for a,b in zip(rgba,expected,strict=True)), (
                            profile,px,py,rgba,expected,
                        )
                        count+=int(witness and rgba==(1.,1.,1.,1.))
                assert (count>0)==(tick==DURING and not legacy_rejects),(profile,index,count)
                seen.append(count)
            return tuple(seen)

        try:
            if profile!="1080p":
                # Exact prior failing shader: a real larger atlas owned by the
                # same graph fails the FHD-only gate and changes neither caption.
                dispatch(program((1920,1080)),DURING)
                assert validate(DURING,legacy_rejects=True)==(0,0)
            shader=program(extent)
            dispatch(shader,BEFORE)
            assert validate(BEFORE)==(0,0)
            dispatch(shader,DURING)
            print(f"{profile}: {width}x{height}, left/right opaque pixels {validate(DURING)}",flush=True)
        finally:
            ids=(U*3)(params.value,atlas_buffer.value,output.value)
            gl("glDeleteBuffers",None,I,P)(len(ids),ids)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dxc",required=True,type=Path)
    parser.add_argument("--packages",required=True,type=Path)
    args=parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="nw21-composition-software-") as directory:
        run(args.dxc.resolve(),args.packages.resolve(),Path(directory))
