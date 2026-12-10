"""Opt-in CPU shader readback: python tests/nw17_film_software.py --dxc PATH.

Requires the DXC SPIR-V backend and Mesa llvmpipe with GL_ARB_gl_spirv (Linux).
No physical GPU, Streamline DLL, NGX, or vendor-device dispatch is involved.
The D3D typed uint t0 becomes a GL storage-buffer view of the same NFS1 words;
all film/guide math is the generated HLSL. Also compile the unmodified D3D
sources to DXIL. Neither this run nor hosted WARP is physical Ada qualification.
"""
from __future__ import annotations

import argparse
import ctypes as C
import functools
import hashlib
import math
import os
from pathlib import Path
import struct
import subprocess
import tempfile

from test_nw13_reconstruction_guides import motion_scene
import nw13_film as film

P=C.c_void_p
I=C.c_int
U=C.c_uint
Z=C.c_ssize_t
UBO=0x8a11
SSBO=0x90d2


class LlvmPipe:
    """Headless software context. Refuse all renderers except llvmpipe."""
    def __init__(self):
        os.environ.update(LIBGL_ALWAYS_SOFTWARE="true",GALLIUM_DRIVER="llvmpipe",
                          EGL_PLATFORM="surfaceless",MESA_SHADER_CACHE_DISABLE="true")
        self.lib=C.CDLL("libEGL.so.1")
        def egl(name,result,*args):
            fn=getattr(self.lib,name);fn.restype=result;fn.argtypes=args
            return fn
        def attributes(*keys):
            return (I*(len(keys)+1))(*keys,0x3038)
        self.lookup=egl("eglGetProcAddress",P,C.c_char_p)
        display=egl("eglGetPlatformDisplay",P,U,P,P)(0x31dd,None,None)
        assert display and egl("eglInitialize",U,P,P,P)(display,None,None)
        assert egl("eglBindAPI",U,U)(0x30a2)
        cfg=P();count=I()
        assert egl("eglChooseConfig",U,P,P,P,I,P)(display,attributes(0x3040,8,0x3033,1),
                                                   C.byref(cfg),1,C.byref(count)) and count.value
        ctx=egl("eglCreateContext",P,P,P,P,P)(display,cfg,None,attributes(0x3098,4,0x30fb,5,0x30fd,1))
        assert ctx and egl("eglMakeCurrent",U,P,P,P,P)(display,None,None,ctx)
        renderer=self.gl("glGetString",C.c_char_p,U)(0x1f01)
        assert b"llvmpipe" in renderer, f"CPU-only validation refused {renderer!r}"
        print(renderer.decode(),flush=True)

    @functools.cache
    def gl(self,name,result,*args):
        addr=self.lookup(name.encode());assert addr, f"missing {name}"
        return C.CFUNCTYPE(result,*args)(addr)

    def shader(self,path,entry):
        data=path.read_bytes();s=self.gl("glCreateShader",U,U)(0x91b9)
        self.gl("glShaderBinary",None,I,P,U,P,I)(1,C.byref(U(s)),0x9551,C.create_string_buffer(data),len(data))
        self.gl("glSpecializeShader",None,U,C.c_char_p,U,P,P)(s,entry.encode(),0,None,None)
        p=self.gl("glCreateProgram",U)()
        self.gl("glAttachShader",None,U,U)(p,s);self.gl("glLinkProgram",None,U)(p)
        self.gl("glDeleteShader",None,U)(s)
        ok=I();self.gl("glGetProgramiv",None,U,U,P)(p,0x8b82,C.byref(ok))
        if not ok.value:
            log=C.create_string_buffer(8192)
            self.gl("glGetProgramInfoLog",None,U,I,P,P)(p,len(log),None,log)
            raise RuntimeError(f"could not link {entry}: {log.value.decode()}")
        return p

    def buffer(self,target,index,data):
        b=U();self.gl("glGenBuffers",None,I,P)(1,C.byref(b))
        self.gl("glBindBuffer",None,U,U)(target,b.value)
        self.gl("glBufferData",None,U,Z,P,U)(target,len(data),C.create_string_buffer(data),0x88e8)
        self.gl("glBindBufferBase",None,U,U,U)(target,index,b.value)
        return b

    def read(self,buff,n):
        data=C.create_string_buffer(n)
        self.gl("glBindBuffer",None,U,U)(SSBO,buff.value)
        self.gl("glGetBufferSubData",None,U,Z,Z,P)(SSBO,0,n,data)
        return list(struct.iter_unpack("<4f",data.raw))

    def dispatch(self,program,dims):
        self.gl("glUseProgram",None,U)(program);self.gl("glDispatchCompute",None,U,U,U)(*dims)
        self.gl("glMemoryBarrier",None,U)(0xffffffff)
        self.gl("glFinish",None)()
        assert self.gl("glGetError",U)()==0


def jitter(t):
    n=t//400%17
    return ((7*n+8)%17-8)/17,((11*n+8)%17-8)/17


def run(dxc,root):
    gl=LlvmPipe()
    @functools.cache
    def program(src,entry):
        stem=hashlib.sha256(src.encode()).hexdigest()[:16]+"-"+entry
        hlsl=root/(stem+".hlsl");spv=root/(stem+".spv");dxil=root/(stem+".dxil")
        common=[dxc,"-E",entry,"-T","cs_6_0","-Ges","-WX","-O3"]
        hlsl.write_text(src);subprocess.run([*common,"-Fo",str(dxil),str(hlsl)],check=True)
        binding="Buffer<uint> sceneWords : register(t0);"
        assert src.count(binding)==1
        hlsl=root/(stem+".software.hlsl")
        hlsl.write_text(src.replace(binding,"Structured"+binding))
        subprocess.run([*common,"-spirv","-fvk-use-gl-layout","-fvk-b-shift","0","0",
                        "-fvk-t-shift","1","0","-fvk-u-shift","2","0","-Fo",str(spv),str(hlsl)],check=True)
        return gl.shader(spv,entry)

    def render(previous=800,**variant):
        graph,node=motion_scene(**variant)
        data,dispatch,work=film.admit_film(graph,node)
        _,recipes,bounds,scene,settings,_=data
        raw=film.packed_scene(scene,recipes,bounds,settings["rendering"]["epsilon"])
        color=film.emit_reconstruction(graph,node,entry_point="FilmSample")
        guide=film.emit_guides(graph,node)
        size=16*dispatch.width*dispatch.height
        buffers=[gl.buffer(UBO,0,struct.pack("<IIff",1600,previous,*jitter(1600))),
                 gl.buffer(SSBO,1,raw),gl.buffer(SSBO,2,bytes(size)),
                 gl.buffer(SSBO,3,bytes(work["prepared_scene_bytes"]))]
        try:
            for entry,groups in [("FilmPrepare","prepared_dispatch_groups"),("FilmRefit","refit_dispatch_groups"),
                                 ("FilmParticles","particle_dispatch_groups")]:
                if work[groups]: gl.dispatch(program(color,entry),work[groups])
            planes=[]
            for src,entry in [(color,"FilmSample"),(guide,"FilmGuides"),
                              (film.emit(graph,node,entry_point="FilmUnjittered"),"FilmUnjittered")]:
                gl.dispatch(program(src,entry),dispatch.groups)
                planes.append(gl.read(buffers[2],size))
            return planes
        finally:
            ids=(U*len(buffers))(*(b.value for b in buffers))
            gl.gl("glDeleteBuffers",None,I,P)(len(ids),ids)

    def at(image,x,y): return image[y*64+x]
    color,guide,unjittered=render();_,other,_=render(previous=1200)
    _,reset,_=render(previous=0xffffffff);_,cut,_=render(cut=True)
    _,rotated,_=render(rotated=True);_,articulated,_=render(articulated=True)
    tinted,dust,_=render(particles=True)
    # Current color's positive view depth reprojects analytically through the
    # independently authored camera translation + moving parent transform.
    x,y=32,24;jx,jy=jitter(1600);f=24/math.tan(math.pi/6)
    d=at(color,x,y)[3];z=(1-.1/d)/(1-.1/32)
    assert 4<d<6 and abs(at(guide,x,y)[0]-z)<1e-6
    assert abs(at(guide,x,y)[1]+f/d)<.001 and abs(at(guide,x,y)[2])<.001
    assert abs(at(other,x,y)[1]+.5*f/d)<.001
    assert all(v[1:]==(0,0,1) for v in [*reset,*cut])
    assert max(abs(a[3]-b[3]) for a,b in zip(color,unjittered) if a[3]<32 and b[3]<32)>.001
    # 90-degree rotation about the child's local Y. The position-only solver
    # would produce last frame's camera+parent translation, not this vector.
    px=(x+.5+jx-32)*d/f;py=-(y+.5+jy-24)*d/f
    expected=f*((6-d)-1)/(6+px)+32-(x+.5+jx)
    expected_y=24-f*py/(6+px)-(y+.5+jy)
    assert abs(at(articulated,x,y)[1]-expected)<.001
    assert abs(at(articulated,x,y)[2]-expected_y)<.001
    # Sky: normalized device far depth, no translation parallax, real camera rotation.
    a,b=20,14;sky=at(guide,a,b);assert sky[0]==1 and abs(sky[1])+abs(sky[2])<.001
    dx=(a+.5+jx-32)/f
    prior=32+f*(6*dx-1)/(dx+6)
    assert abs(at(rotated,a,b)[1]-(prior-(a+.5+jx)))<.001
    # Off-screen motion still points to the true previous location, not a
    # zero vector. History bias marks the absent predecessor sample.
    x0=1; dx=(x0+.5+jx-32)/f; outside=32+f*(6*dx-1)/(dx+6)
    assert outside<0 and at(rotated,x0,b)[3]==1
    assert abs(at(rotated,x0,b)[1]-(outside-x0-.5-jx))<.001
    # Alpha-blended particles bias history without pretending to move an
    # opaque surface; tinted pixels retain the same underlying depth/motion.
    ids=[i for i,v in enumerate(dust) if .05<v[3]<1]
    assert ids and all(dust[i][:3]==guide[i][:3] for i in ids)
    assert any(max(abs(tinted[i][j]-color[i][j]) for j in range(3))>.01 for i in ids)
    print(f"64x48 actual shader readback: depth={z:.7f}; motion 1600<-800={at(guide,x,y)[1]:.6f}; "
          f"1600<-1200={at(other,x,y)[1]:.6f}; rotated object={at(articulated,x,y)[1]:.6f}; "
          f"rotated sky={at(rotated,a,b)[1]:.6f}; {len(ids)} translucent pixels; reset and cut clear.")


if __name__=="__main__":
    arg=argparse.ArgumentParser(description=__doc__);arg.add_argument("--dxc",required=True)
    with tempfile.TemporaryDirectory(prefix="nw17-software-") as work:
        run(str(Path(arg.parse_args().dxc).resolve()),Path(work))
