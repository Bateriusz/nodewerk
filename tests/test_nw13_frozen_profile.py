"""Preserve the scalar/vector-only 256 KiB historical player profile."""
from pathlib import Path
import shutil
import subprocess

from test_nw14_native import ROOT, export, nw09_export, nwp
import film_readback
import nw07_export
import pytest


@pytest.fixture(scope="module", params=[False, True], ids=["full", "frozen"])
def profile_reader(tmp_path_factory,request):
    frozen=request.param
    build=tmp_path_factory.mktemp("film-profile")
    compiler=shutil.which("c++") or shutil.which("clang++") or shutil.which("cl")
    assert compiler, "native package profile test requires a C++20 compiler"
    exe=build/"reader.exe"
    sources=[str(ROOT/"tests/nw13_frozen_profile.cpp"),str(ROOT/"src/package/nwp_format.cpp")]
    define=f"NW05_FROZEN_EMBEDDED_SPECIALIZATION={int(frozen)}"
    if Path(compiler).stem.lower()=="cl":
        command=[compiler,"/nologo","/std:c++20","/EHs-c-","/GR-","/D_HAS_EXCEPTIONS=0",
                 f"/D{define}",f"/I{ROOT/'src'}",*sources,f"/Fe:{exe}"]
    else:
        command=[compiler,"-std=c++20","-O2","-fno-exceptions","-fno-rtti",
                 "-D"+define,"-I"+str(ROOT/"src"),*sources,"-o",str(exe)]
    subprocess.run(command,cwd=build,check=True)
    return exe,frozen


@pytest.fixture(scope="module")
def exports(tmp_path_factory):
    build=tmp_path_factory.mktemp("film-profile-input")
    dxc=nw09_export._test_dxc(build/"dxc")
    graph=build/"scene.nwgraph"
    graph.write_text(film_readback.make_graph(96,64),encoding="utf-8",newline="\n")
    return graph,dxc


def test_frozen_profile_rejects_stateless_nfs1_not_historical_vectors(
        tmp_path,monkeypatch,profile_reader,exports):
    monkeypatch.setenv("NODEWERK_NW03_TEST_DIGEST","1")
    exe,frozen=profile_reader
    graph,dxc=exports
    live=export.export_graph(graph,tmp_path/"full",allow_test_payloads=True,dxc_executable=dxc)
    artifact=live.artifacts[nwp.COMMON_PROFILE_ID]
    assert not artifact.package.history and artifact.package.audio_song is None
    assert any(p.type=="film_scene_v1" for p in artifact.package.parameters)
    package=tmp_path/"film.nwp"
    package.write_bytes(artifact.package_bytes)
    assert subprocess.run([str(exe),str(package)],check=False).returncode==int(frozen)
    if not frozen:
        subprocess.run([str(exe)],check=True)

    canonical=ROOT/nw07_export.load_canonical_config()["graph"]
    old=export.export_graph(canonical,tmp_path/"canonical",allow_test_payloads=True,
        dxc_executable=dxc,settings=export.ExportSettings(frozen_embedded_specialization=True))
    artifact=old.artifacts[nwp.COMMON_PROFILE_ID]
    assert artifact.package.parameters
    assert all(len(p.value)<=16 for p in artifact.package.parameters)
    package=tmp_path/"canonical.nwp"
    package.write_bytes(artifact.package_bytes)
    subprocess.run([str(exe),str(package)],check=True)


def test_frozen_stateless_film_export_fails_before_publication(tmp_path,monkeypatch,exports):
    monkeypatch.setenv("NODEWERK_NW03_TEST_DIGEST","1")
    graph,dxc=exports
    out=tmp_path/"incompatible"
    with pytest.raises(export.ExportError,match=r"NFS1.*full package player"):
        export.export_graph(graph,out,allow_test_payloads=True,dxc_executable=dxc,
            settings=export.ExportSettings(frozen_embedded_specialization=True))
    assert not out.exists()
