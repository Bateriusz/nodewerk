"""Source-shaped depth-aware reference; physical effects are not a Bloom proxy."""
from pathlib import Path
import math
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))
import film_depth_of_field as dof
from test_nw13_film_numeric import native_reader

PD=dict(focal_depth=1.,focus_range=4.,unfocus_range=4.,medium_radius=5.,large_radius=8.5)


def test_dof_circle_and_kernel_are_depth_dependent_conservative():
    d=dof.parse(PD)
    assert [dof.circle(d,z) for z in (0.,1.,5.,6.,7.,8.,9.,100.)]==[0,0,0,.25,.5,.75,1,1]
    assert dof.blend_weights(0)==(1.,0.,0.,0.)
    assert dof.blend_weights(.5)==pytest.approx((1/17,1.,0.,0.))
    assert dof.blend_weights(.625)==pytest.approx((1/34,.5,.5,0.))
    assert dof.blend_weights(.75)==(0.,0.,1.,0.)
    assert dof.blend_weights(1)==(0.,0.,0.,1.)
    for radius in (1/4,2.,4.25,8.,64.):
        taps=dof.kernel(radius)
        assert len(taps)<=16 and sum(1 for x in taps if x[-1])==1
        assert sum(t[2] for t in taps)==pytest.approx(1.)
    for key in ("unfocus_range","large_radius"):
        with pytest.raises(ValueError):
            dof.parse(PD|{key:0.})
    q=dof.parse(PD|{"focal_depth":8192.,"focus_range":0.,"unfocus_range":2**-10})
    assert dof.circle(q,8192.+2**-12)==0. # rounds to the stored center depth
    assert dof.circle(q,8192.+2**-10)==1.
    assert dof.circle(q,8192.-2**-11)==.5 # representable neighboring lower depth
    with pytest.raises(ValueError,match="finite nonnegative"):
        dof.circle(q,10**40)



def test_dof_preserves_in_focus_detail_and_blocks_background_spill():
    d=dof.parse(PD)
    color=lambda x,y:(1.,0.,0.) if x in (4,5) else (0.,0.,1.)
    z=lambda x,y:1. if x in (4,5) else 12.
    q=lambda x,y:12.
    image=dof.compose(d,13,9,color,z,q)
    assert image(4,4)==color(4,4)
    assert image(5,4)==color(5,4)
    assert image(5,4)[2]==0. # quarter-depth would select strong blur without near-depth guard
    # A nonuniform far image actually blurs; this is not a no-op on depth.
    # The source CoC pass point-samples to half-size, so use visible
    # features wider than one source pixel (Nyquist aliasing isn't blur).
    bars=lambda x,y:(float((x//3+y//3)%2),0.,0.)
    back=dof.compose(d,13,9,bars,lambda *_:12.,lambda *_:12.)
    assert 0<back(4,4)[0]<1
    assert back(4,4)!=bars(4,4)


def test_dof_constant_source_and_extent_or_invalid_data():
    d=dof.parse(PD)
    for h,w in ((1,1),(3,5),(9,14)):
        image=dof.compose(d,w,h,lambda *_:(.3,.5,.7),lambda *_:8.,lambda *_:8.)
        assert image(0,0)==pytest.approx((.3,.5,.7))
        assert image(w-1,h-1)==pytest.approx((.3,.5,.7))
        with pytest.raises(ValueError,match="outside raster"):
            image(w,h)
    broken=dof.compose(d,4,4,lambda *_:(0,0,0),lambda *_:8.,lambda *_:math.nan)
    with pytest.raises(ValueError,match="quarter-depth evidence"):
        broken(0,0)


def _ordinary_graph(tmp_path,order,*,tag="post"):
    import json
    import nw03_compiler as compiler
    import nw13_film as film
    base=ROOT/"productions/nw20/c_pre_ab"
    geometry,scene,prod=[json.loads(base.with_suffix("."+s+".json").read_bytes()) for s in ("geometry","scene","production")]
    prod["rendering"].update(width=65,height=37)
    if order:
        screen=prod["analytic_surfaces"]["screen"]
        screen.update(order=list(order),depth_of_field=PD|{"focus_range":.15})
        # The source-like default high threshold disables Bloom at this
        # deliberately tiny fixture. Use a visible non-saturating lobe to
        # exercise the actual noncommutative order of all three stages.
        screen["bloom"].update(highlight=[.04]*3,mask_amplitude=2,blur_amplitude=1,amplitude=.8)
    path=tmp_path/(tag+".nwgraph")
    path.write_text(film.import_graph(geometry,scene,prod,source_name=path.name),encoding="utf-8",newline="\n")
    return path,compiler.load_graph(path)


def test_dof_actual_film_order_and_independent_quarter_rays(tmp_path):
    from film_surface_screen import DEPTH_ORDERS,ordered_entries
    import nw13_film as film
    region=(31,17,34,20)
    images=[]
    for i,order in enumerate(DEPTH_ORDERS):
        path,graph=_ordinary_graph(tmp_path,order,tag=str(i))
        root=graph.nodes["film"]
        oracle=film.FrameOracle(graph,root)
        _,_,work=film.admit_film(graph,root)
        assert work["depth_of_field_depth_samples"]==384
        emitted=film.emit(graph,root,entry_point="CSMain")
        assert ordered_entries(order)[-1]=="FilmSurfaceFinalize"
        assert all("void "+e+"(" in emitted for e in ordered_entries(order))
        assert "float2 uv=(float2(pixel.xy)+.5)/float2(DW,DH)" in emitted
        assert "preparedScene.Store(dofZAddress(pixel.xy,0u),asuint(depth))" in emitted
        pixels,depth,_=oracle.sample(0,region)
        assert len(depth)==9 and all(math.isfinite(z) for z in depth)
        assert len(pixels)==36 and pixels[3::4]==[1.]*9
        images.append(pixels)
    assert len({tuple(image) for image in images})==3
    with pytest.raises(ValueError,match="admitted ordered post"):
        path,graph=_ordinary_graph(tmp_path,("dof","ao","bloom"),tag="bad-order")
        film.FrameOracle(graph,graph.nodes["film"])


def test_dof_binary_schedule_agrees_in_both_real_readers(tmp_path,monkeypatch,native_reader):
    import shutil
    from dataclasses import replace
    import film_surface_screen as screen
    import nw03_compiler as compiler
    import nw13_film as film
    import nwp_package as nwp
    dxc=shutil.which("dxc")
    if dxc:
        options={"allow_unpinned_dxc":True}
    else:
        # The portable gate still exercises the complete real wire compiler
        # and both readers without DXC. It does not claim shader execution.
        import nw09_export
        dxc=nw09_export._test_dxc(tmp_path/"transport-only-dxc")
        monkeypatch.setenv("NODEWERK_NW03_TEST_DIGEST","1")
        options={"allow_test_payloads":True}
    order=("bloom","ao","dof")
    path,graph=_ordinary_graph(tmp_path,order)
    root=graph.nodes["film"]
    _,_,work=film.admit_film(graph,root)
    out=tmp_path/"dof.nwp"
    compiler.compile_package(path,out,document=graph,dxc_executable=dxc,**options)
    good=out.read_bytes()
    package=nwp.decode_package(good,allow_dev=True)
    native_reader(tmp_path/"good-native.nwp",good,True)
    entries=screen.ordered_entries(order)
    assert tuple(s.entry_point for s in package.shaders if s.entry_point.startswith("FilmSurface"))==entries
    layout={d.name:d.size_bytes for d in package.resources}
    assert layout["film_prepared"]==work["prepared_scene_bytes"]
    assert screen.scratch_bytes(65,37,True)-screen.scratch_bytes(65,37)==32*33*19+40*17*10
    valid,issues=nwp.validate_package_bytes(out.read_bytes(),allow_dev=True)
    assert valid and not issues

    # The production NW-05 entrypoint rebuilds the frame program from the
    # optimized graph after NW-03 compilation. Exercise that *second*
    # lowering as well: successful direct compilation alone missed the
    # hosted c_pre_d regression. No Windows link or adapter is needed to
    # run both real wire validators here.
    import nw05_export as export
    import nw09_export
    # The release exporter intentionally refuses a developer DXC version;
    # use its explicit portable wire mode here. The direct/Inline compile
    # above and below still use real developer DXC whenever available.
    with monkeypatch.context() as portable:
        portable.setenv("NODEWERK_NW03_TEST_DIGEST","1")
        result=export.export_graph(path,tmp_path/"optimized-export",allow_test_payloads=True,
                                  dxc_executable=nw09_export._test_dxc(tmp_path/"optimized-dxc"))
    exported=result.artifacts[nwp.COMMON_PROFILE_ID].package_bytes
    exported_path=tmp_path/"optimized-native.nwp"
    native_reader(exported_path,exported,True)
    optimized=nwp.decode_package(exported,allow_dev=True)
    shader_entries={s.shader_id:s.entry_point for s in optimized.shaders}
    expected_grids={
        "FilmSurfaceDofDepth":(3,2,1),"FilmSurfaceDofMedium":(5,3,1),
        "FilmSurfaceDofQuarter":(3,2,1),"FilmSurfaceDofBlur":(3,2,1),
    }
    observed={}
    for i,op in enumerate(optimized.frame):
        if op.opcode!="frame.dispatch":
            continue
        entry=shader_entries[op.operands[3].value]
        if entry.startswith("FilmSurface"):
            assert entry not in observed
            observed[entry]=tuple(a.value for a in op.operands[:3])
            assert {(v.opcode,tuple(a.value for a in v.operands)) for v in optimized.frame[i-2:i]}=={
                ("frame.barrier",(4,2)),("frame.barrier",(4,7))}
    assert tuple(observed)==entries
    assert observed=={entry:expected_grids.get(entry,(9,5,1)) for entry in entries}

    def validate_changes(package,label):
        assert any(item["code"]=="package_film_prepared_scene" for item in nwp.validate_package_model(package))
        # Construct a correctly checksummed malformed package only for the test,
        # then exercise the actual decoder with normal strict validation.
        with monkeypatch.context() as unsafe:
            unsafe.setattr(nwp,"validate_package_model",lambda *a,**kw:[])
            wire=nwp.encode_package(package)
        v,diag=nwp.validate_package_bytes(wire,allow_dev=True)
        assert not v and any(item["code"]=="package_film_prepared_scene" for item in diag)
        native_reader(tmp_path/(label+".nwp"),wire,False)
    shader_id=next(s.shader_id for s in package.shaders if s.entry_point=="FilmSurfaceDofDepth")
    call=next(i for i,op in enumerate(package.frame) if op.opcode=="frame.dispatch" and op.operands[3].value==shader_id)
    shape=package.frame[call].operands
    assert tuple(a.value for a in shape)==(3,2,1,shader_id)
    frame=list(package.frame); frame[call]=replace(frame[call],operands=(replace(shape[0],value=2),*shape[1:]))
    validate_changes(replace(package,frame=tuple(frame)),"wrong-quarter-grid")
    frame=list(package.frame);frame.pop(call-1)
    validate_changes(replace(package,frame=tuple(frame)),"missing-output-barrier")
    resources=tuple(replace(x,size_bytes=x.size_bytes-4) if x.name=="film_prepared" else x for x in package.resources)
    validate_changes(replace(package,resources=resources),"short-prepared")
    shaders=tuple(replace(x,entry_point="FilmSurfaceDofBlur") if x.shader_id==shader_id else x for x in package.shaders)
    validate_changes(replace(package,shaders=shaders),"wrong-ordered-entry")
    if "allow_unpinned_dxc" in options:
        inline=film.compile_inline_ray_payload(graph,tmp_path/"inline",Path(dxc),allow_unpinned_dxc=True)
        assert inline["inline_shader_bytes"]>0
    # Open an existing ordinary opt-out package and the new ordered package
    # using only the actual physical helper archive closure. No shared source
    # tree, cwd imports, environment path, or compiler is available there.
    old_path,old_graph=_ordinary_graph(tmp_path,None,tag="existing")
    old_out=tmp_path/"existing.nwp"
    compiler.compile_package(old_path,old_out,document=old_graph,dxc_executable=dxc,**options)
    import nw13_physical_film as handoff
    import subprocess
    archive=tmp_path/"physical-helper-archive"
    helpers=archive/"tools"
    helpers.mkdir(parents=True)
    for name in handoff.HELPERS:
        shutil.copyfile(ROOT/"tools"/name,helpers/name)
    script=("import sys; from pathlib import Path; sys.path.insert(0,sys.argv[1]); "
            "from nw13_physical_film import nwp; "
            "out=[nwp.decode_package(Path(p).read_bytes()) for p in sys.argv[2:]]; "
            "assert len(out[1].shaders)==len(out[2].shaders)>len(out[0].shaders)")
    call=[sys.executable,"-I","-c",script,str(helpers),str(old_out),str(out),str(exported_path)]
    passed=subprocess.run(call,cwd=archive,text=True,capture_output=True,check=False)
    assert passed.returncode==0,passed.stderr
    (helpers/"film_surface_screen.py").unlink()
    missed=subprocess.run(call,cwd=archive,text=True,capture_output=True,check=False)
    assert missed.returncode!=0 and "No module named 'film_surface_screen'" in missed.stderr
