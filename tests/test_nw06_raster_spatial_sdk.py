"""Isolated delivered reader and source-SDK closure for raster v3.

Reader fixtures use explicit structural DXIL. The source-SDK control invokes
the real ordinary compiler and DXC from a separate tree with isolated imports.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

import pytest

from test_nw06_raster_spatial_package import linked_model, source_model
from test_nw06_raster_spatial_source import real_dxc

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nwp_package as wire


@pytest.mark.parametrize("owner", ["nw11", "nw13"])
def test_extracted_shipping_reader_closure_accepts_v3_without_source_compiler(tmp_path, owner):
    from nw11_build_bundle import TOOL_FILES
    from nw13_physical_film import HELPERS
    helpers = TOOL_FILES if owner == "nw11" else HELPERS
    models = [("neutral.nwp", source_model()), ("source.nwp", source_model("source-filter"))]
    if owner == "nw13":
        source = tmp_path / "mixed-source"; source.mkdir()
        models.append(("mixed.nwp", linked_model(source, (3840, 2160))))
    archive_path = tmp_path / "shipping.zip"
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_STORED) as archive:
        for name in helpers:
            archive.write(ROOT / "tools" / name, "tools/" + name)
        for name, model in models:
            archive.writestr(name, wire.encode_package(model))
    extracted = tmp_path / "extracted"
    with zipfile.ZipFile(archive_path) as archive:
        archive.extractall(extracted)
    script = """import importlib.util, json, pathlib, sys
root = pathlib.Path.cwd()
sys.path.insert(0, str(root / 'tools'))
for name in ('nw03_compiler', 'nw06_raster_shaders', 'nw06_multipart_images'):
    assert importlib.util.find_spec(name) is None
assert pathlib.Path(importlib.util.find_spec('nw06_raster').origin).resolve() == root/'tools/nw06_raster.py'
assert 'nw06_raster' not in sys.modules
import nwp_package, nwp_raster, nw06_raster_spatial
for module in (nwp_package, nwp_raster, nw06_raster_spatial):
    assert pathlib.Path(module.__file__).resolve().is_relative_to(root)
for name in json.loads(sys.argv[1]):
    raw = pathlib.Path(name).read_bytes()
    model = nwp_package.decode_package(raw, allow_dev=True)
    assert nwp_package.encode_package(model) == raw
    proof = nwp_raster.parse_ownership(model)
    assert proof.banks
    assert sum(r.pass_family == nwp_raster.SPATIAL for r in model.resources) == 2 * len(proof.banks)
assert 'nw06_raster' not in sys.modules
"""
    argv = [sys.executable, "-I", "-B", "-S", "-c", script, json.dumps([name for name, _ in models])]
    result = subprocess.run(argv, cwd=extracted, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    (extracted / "tools/nw06_raster_spatial.py").unlink()
    missing = subprocess.run(argv, cwd=extracted, capture_output=True, text=True, timeout=30)
    assert missing.returncode != 0 and "nw06_raster_spatial" in missing.stderr


def test_isolated_source_sdk_compiles_saved_v3_and_fails_without_its_helper(real_dxc, tmp_path):
    sdk = tmp_path / "sdk"
    for folder in ("tools", "schemas", "src/graph", "shaders"):
        shutil.copytree(ROOT / folder, sdk / folder, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for path in ("benchmarks/toolchain-manifest.v1.json", "fixtures/graphs/golden-field-digests.json"):
        (sdk / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / path, sdk / path)
    shutil.copyfile(ROOT / "fixtures/nw06/raster-spatial/neutral-filter-a.nwgraph", sdk / "saved.nwgraph")
    env = os.environ.copy()
    env.pop("NODEWERK_NW03_TEST_DIGEST", None)
    env.pop("PYTHONPATH", None)
    script = """import pathlib, sys
root = pathlib.Path.cwd()
sys.path.insert(0, str(root / 'tools'))
import nw03_compiler, nw06_raster, nw06_raster_spatial, nwp_package, nwp_raster
for module in (nw03_compiler, nw06_raster, nw06_raster_spatial, nwp_package, nwp_raster):
    assert pathlib.Path(module.__file__).resolve().is_relative_to(root)
report = nw03_compiler.compile_package(root / 'saved.nwgraph', root / 'compiled.nwp',
    dxc_executable=sys.argv[1], allow_unpinned_dxc=sys.platform != 'win32')
assert report['source_graph']['semantic_digest_test_identity'] is False
raw = (root / 'compiled.nwp').read_bytes()
model = nwp_package.decode_package(raw, allow_dev=True)
assert nwp_package.encode_package(model) == raw
assert len(nwp_raster.parse_ownership(model).banks) == 1
assert sum(r.pass_family == nwp_raster.SPATIAL for r in model.resources) == 2
for shader in model.shaders:
    checked = nw03_compiler.validate_dxil_container(shader.blob, allow_test_container=False,
        reject_debug_reflection=True)
    assert checked['shader_model'] == shader.target and checked['feature_flags'] == 0
"""
    argv = [sys.executable, "-I", "-B", "-S", "-c", script, real_dxc]
    result = subprocess.run(argv, cwd=sdk, env=env, capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr
    (sdk / "tools/nw06_raster_spatial.py").unlink()
    (sdk / "compiled.nwp").unlink()
    missing = subprocess.run(argv, cwd=sdk, env=env, capture_output=True, text=True, timeout=30)
    assert missing.returncode != 0 and "nw06_raster_spatial" in missing.stderr
    assert not (sdk / "compiled.nwp").exists()
