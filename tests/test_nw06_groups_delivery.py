"""Neutral two-group authoring, source SDK, shipped readers and private PE checks."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

import pytest

from test_nw06_groups_wire import GRAPHS, ROOT, document, standalone
from test_nw06_retained_two_light_source_native import native_helper
import nw03_compiler as compiler
import nw05_export as export
import nw06_retained_geometry_recipe as recipe
import nw08_editor as editor
import nwp_package as wire
import nwp_retained


@pytest.fixture(autouse=True)
def require_canonical_identity(monkeypatch):
    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST", raising=False)


def git_identity(name, expected):
    path = (GRAPHS / name).relative_to(ROOT).as_posix()
    args = ["git", "-c", "core.autocrlf=true", "cat-file"]
    blob = subprocess.check_output([*args, "blob", "HEAD:"+path], cwd=ROOT, timeout=20)
    filtered = subprocess.check_output([*args, "--filters", "--path="+path, "HEAD:"+path], cwd=ROOT, timeout=20)
    assert blob == filtered == (ROOT / path).read_bytes()
    assert sha256(blob).hexdigest() == expected
    return blob


def test_authenticated_neutral_inputs_and_lf_filter():
    git_identity("neutral-two-group.nwgraph", "dddc9a1a58eeb348416b73674cb176a16f50433c8e6e39ffb9517386cb3dd144")
    git_identity("neutral-two-group-edited.nwgraph", "50c513f41bd1632015056e5427ef4df73f8648898ffe9562f4e86f18a3ab302c")
    spec = json.loads(git_identity("two-group-lit-spec.json",
        "db34746378dc74c6d9e6e37de7985f341b2a11d9ce43ebd5ea810ccd8cf80f89"))
    assert [len(spec["groups"][f"neutral:{tick}"]["controls"]) for tick in (6000,21000)] == [15,18]
    model = standalone(document=document())
    assert sum(r.size_bytes for r in model.resources) == 14059440
    assert [sha256(p.value).hexdigest() for p in model.parameters if p.type == recipe.TYPE] == [
        "95e08cb17165dc265859bb8ba2e754bc4505d34aa7771f88fca227df7c364084",
        "8ffe39dd1772d49c2c77a3816ba0c730f0bf2f07c0a3acc9d739909e1e73c616"]


def edited_session(tmp_path):
    session = editor.GraphEditorSession.open(GRAPHS / "neutral-two-group.nwgraph")
    original = session.semantic_digest
    changed = document(name="neutral-two-group-edited")
    target, = [name for name, node in session.document.nodes.items() if node.params != changed.nodes[name].params]
    assert session.set_parameter(target, "recipe", changed.nodes[target].params["recipe"]).valid
    edited = session.semantic_digest
    assert original != edited and session.semantic_digest_canonical
    assert not session.set_parameter("mesh_aux", "recipe", ["{}"]).valid
    assert session.semantic_digest == edited
    assert session.undo().valid and session.semantic_digest == original
    assert session.redo().valid and session.semantic_digest == edited
    reopened = editor.GraphEditorSession.open(session.save(tmp_path / "edited.nwgraph"))
    assert reopened.semantic_digest == edited and reopened.semantic_digest_canonical
    return reopened


def test_invalid_auxiliary_edit_retains_last_valid_source_and_undo(native_helper, tmp_path, monkeypatch):
    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST", raising=False)
    assert edited_session(tmp_path).semantic_digest == document(name="neutral-two-group-edited").semantic_identity().digest


def isolated(root, script, *args, timeout=30):
    env = os.environ.copy()
    for key in ("NODEWERK_NW03_TEST_DIGEST", "PYTHONPATH"):
        env.pop(key, None)
    return subprocess.run([sys.executable, "-I", "-B", "-S", "-c", script, *args], env=env, cwd=root,
                          capture_output=True, text=True, timeout=timeout)


@pytest.mark.parametrize("owner", ["nw11", "nw13"])
def test_source_free_group_reader_requires_wire_and_draw_helpers(tmp_path, owner):
    from nw11_build_bundle import TOOL_FILES
    from nw13_physical_film import HELPERS
    packages = {"ordinary": document(), "deformed": compiler.load_graph(GRAPHS / "neutral-group-deformation.nwgraph")}
    with zipfile.ZipFile(tmp_path / "reader.zip", "w") as archive:
        for name in (TOOL_FILES if owner == "nw11" else HELPERS):
            archive.write(ROOT / "tools" / name, "tools/"+name)
        for label, source in packages.items():
            archive.writestr(label + ".nwp", wire.encode_package(standalone(document=source)))
    extracted = tmp_path / "separate"
    with zipfile.ZipFile(tmp_path / "reader.zip") as archive:
        archive.extractall(extracted)
    script = """import importlib.util, pathlib, sys
root = pathlib.Path.cwd()
sys.path.insert(0, str(root / "tools"))
for name in ("nw03_compiler", "nw06_static_group", "nw06_retained_groups", "nw06_static_deform"):
    assert importlib.util.find_spec(name) is None
import nwp_package, nwp_retained
for label in ("ordinary", "deformed"):
    data = (root / (label + ".nwp")).read_bytes()
    model = nwp_package.decode_package(data, allow_dev=True)
    assert nwp_package.encode_package(model) == data
    assert [b.version for b in nwp_retained.parse_ownership(model).banks] == [6]
"""
    ok = isolated(extracted, script)
    assert ok.returncode == 0, ok.stderr
    for name in ("nw06_retained_geometry_wire", "nwp_retained_v3", "nwp_retained_geometry_recipe"):
        path = extracted / "tools" / (name+".py")
        saved = path.read_bytes()
        path.unlink()
        rejected = isolated(extracted, script)
        assert rejected.returncode and name in rejected.stderr, rejected.stderr
        path.write_bytes(saved)


def test_separate_compiler_sdk_exports_real_group_program(tmp_path):
    dxc = compiler.resolve_dxc()
    if not dxc or compiler._nw02_digest_compiler() is None:
        pytest.skip("real DXC and C++20 are required for isolated group export")
    sdk = tmp_path / "sdk"
    for folder in ("tools", "schemas", "src/graph", "shaders"):
        shutil.copytree(ROOT / folder, sdk / folder, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for path in ("benchmarks/toolchain-manifest.v1.json", "fixtures/graphs/golden-field-digests.json"):
        (sdk / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / path, sdk / path)
    shutil.copyfile(GRAPHS / "neutral-two-group.nwgraph", sdk / "source.nwgraph")
    script = """import pathlib, sys
root = pathlib.Path.cwd()
sys.path.insert(0, str(root / "tools"))
import nw03_compiler, nwp_package, nwp_retained
report = nw03_compiler.compile_package(root / "source.nwgraph", root / "proof.nwp",
    dxc_executable=sys.argv[1], allow_unpinned_dxc=sys.platform != "win32")
assert report["source_graph"]["semantic_digest_test_identity"] is False
raw = (root / "proof.nwp").read_bytes()
model = nwp_package.decode_package(raw, allow_dev=True)
assert nwp_package.encode_package(model) == raw and len(model.shaders) == 78
assert [b.version for b in nwp_retained.parse_ownership(model).banks] == [6]
for name in ("nw03_compiler", "nw06_static_group", "nw06_static_group_shader", "nw06_retained_groups"):
    assert pathlib.Path(sys.modules[name].__file__).resolve().is_relative_to(root)
for shader in model.shaders:
    result = nw03_compiler.validate_dxil_container(shader.blob, allow_test_container=False,
        reject_debug_reflection=True)
    assert result["shader_model"] == shader.target and result["feature_flags"] == 0
"""
    ok = isolated(sdk, script, str(dxc), timeout=180)
    assert ok.returncode == 0, ok.stderr
    (sdk / "proof.nwp").unlink()
    (sdk / "tools/nw06_static_group.py").unlink()
    bad = isolated(sdk, script, str(dxc))
    assert bad.returncode and "nw06_static_group" in bad.stderr and not (sdk / "proof.nwp").exists(), bad.stderr


@pytest.mark.skipif(os.name != "nt", reason="pinned Windows group export and CPU-only package checker required")
def test_real_windows_two_group_studio_export_and_native_reader(tmp_path, monkeypatch):
    """Reuse the spatial node's authenticated checker. Never launch the exported player."""
    from ci import release_inputs
    from native_uhd_smoke import checker_output
    import production_distribution as shipping

    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST", raising=False)
    source = shipping.git(ROOT, "rev-parse", "HEAD").decode().strip()
    template = Path(os.environ["NW08A_PLAYER_TEMPLATE"])
    dxc = Path(os.environ["NW08A_DXC_EXE"])
    build = export._cmake_build_root_from_template(template)
    checker = build / "nw06_capability_check.exe"

    def snapshot():
        facts = release_inputs.configuration(build)
        shipping.verify_build_facts(facts, {"source": source}, ROOT, native=True)
        cmake = Path(release_inputs.cache_entries(build)["CMAKE_COMMAND"][1])
        assert cmake.name.lower() == "cmake.exe"
        identities = []
        for path in (template, checker, build/"CMakeCache.txt", cmake, dxc):
            assert path.is_absolute() and path.is_file() and not path.is_symlink()
            identities.append((path.stat().st_size, sha256(path.read_bytes()).hexdigest()))
        assert identities[-1][1] == facts["tools"]["NW_DXC_EXECUTABLE"]
        return facts, identities

    original = snapshot()
    private = tmp_path / "private-group-build"
    assert not private.exists() and private.resolve() != build.resolve()
    settings = export.ExportSettings(byte_ceiling=None, player_template=str(template),
                                     specialized_build_root=str(private))
    result = edited_session(tmp_path).export(tmp_path / "export", settings=settings, dxc_executable=str(dxc))
    assert snapshot() == original and not private.samefile(build)
    facts = release_inputs.configuration(private)
    shipping.verify_build_facts(facts, {"source": source}, ROOT, native=True)
    assert facts["tools"] == original[0]["tools"]
    assert all(facts["effective"][flag] == "OFF" for flag in ("NW_BUILD_AUDIO", "NW_GENERATED_PLAYER_AUDIO"))
    artifact = result.artifacts[wire.COMMON_PROFILE_ID]
    model = wire.decode_package(artifact.package_bytes, allow_dev=False)
    bank, = nwp_retained.parse_ownership(model).banks
    assert model.flags == 1 and bank.version == 6 and len(bank.rows) == 20
    assert len(model.resources) == 49 and len(model.root_signatures) == 12 and len(model.shaders) == 78
    assert sum(op.opcode == "init.dispatch" for op in model.initialization) == 37
    raw, manifest = export.extract_embedded_package(artifact.executable_bytes)
    assert raw == artifact.package_bytes and json.loads(manifest) == artifact.manifest
    folder = Path(result.output_directory)
    assert (folder / artifact.executable_name).read_bytes() == artifact.executable_bytes
    package, = folder.glob("*.nwp")
    assert package.read_bytes() == raw
    checked = subprocess.run([str(checker), str(package)], cwd=ROOT, timeout=30, check=True,
                             text=True, capture_output=True)
    assert checked.stdout == checker_output(model) and not checked.stderr
    assert snapshot() == original and facts == release_inputs.configuration(private)
