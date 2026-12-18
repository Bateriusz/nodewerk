"""Real NW-02 source admission and Studio roundtrip for sampled INIT graphs."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nw03_compiler as compiler
import nw06_retained as retained
import nw08_editor as editor

SOURCES = ROOT / "fixtures/nw06/retained-sampled"


@pytest.fixture(autouse=True)
def no_test_identity(monkeypatch):
    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST", raising=False)


@pytest.fixture
def native_helper():
    executable = compiler._ensure_nw02_digest_binary()
    if executable is None:
        if compiler._nw02_digest_compiler() is None:
            pytest.skip("real sampled source tests require a C++20 compiler")
        pytest.fail("the real NW-02 sampled source helper did not build")
    with compiler._verified_nw02_executable(executable.resolve(), executable.parent.resolve()):
        yield executable


def native(executable, command, path=None):
    arguments = [str(executable), command]
    if path is not None:
        arguments.append(str(path))
    return subprocess.run(arguments, capture_output=True, text=True, check=False, timeout=30)


def document(name="proposed-source"):
    return compiler.load_graph(SOURCES / (name + ".nwgraph"))


def parameter(graph, node, key):
    return json.loads(graph.nodes[node].params[key][0])


def set_parameter(graph, node, key, value):
    graph.nodes[node].params[key] = [json.dumps(value, separators=(",", ":"))]


def two_mapped_banks():
    graph = document()
    for source, target in (("house_aux", "house"), ("retained_aux", "retained"),
                           ("pattern", "pattern_0")):
        graph.nodes[target] = deepcopy(graph.nodes[source])
        graph.nodes[target].node_id = target
    graph.nodes["retained"].inputs = {
        "mesh": ("house", "out"), "material_texture": ("pattern_0", "out")}
    recipe = parameter(graph, "pattern_0", "recipe")
    recipe.update(width=32, height=16)
    set_parameter(graph, "pattern_0", "recipe", recipe)
    return graph


def single_mapped_bank(*, sampled_only=False):
    graph = document()
    render = graph.nodes["render"]
    render.inputs = {"mesh": render.inputs["mesh_aux"], "texture": render.inputs["texture_aux"]}
    render.params["observed_image"] = ["0"]
    receivers = parameter(graph, "render", "receiver_materials")
    receivers["rows"] = [{**receivers["rows"][1], "mesh_input": "mesh", "texture_input": "texture"}]
    set_parameter(graph, "render", "receiver_materials", receivers)
    for name in ("fragments", "retained", "house"):
        del graph.nodes[name]
    if sampled_only:
        materials = parameter(graph, "retained_aux", "materials")
        materials["rows"] = [row for row in materials["rows"] if row["kind"] == "sampled"]
        assembly = parameter(graph, "house_aux", "recipe")
        assembly["placements"] = [row for row in assembly["placements"] if row["material"] == 15704]
        used = {row["prototype"] for row in assembly["placements"]}
        assembly["prototypes"] = [row for row in assembly["prototypes"] if row["id"] in used]
        assembly["range_order"] = [row for row in assembly["range_order"] if row[0] == 15704]
        set_parameter(graph, "retained_aux", "materials", materials)
        set_parameter(graph, "house_aux", "recipe", assembly)
    return graph


def positive_graph(case):
    if case.startswith("proposed-"):
        return document(case)
    if case == "both-mapped-banks":
        return two_mapped_banks()
    if case in ("single-mapped-bank", "sampled-only-palette"):
        return single_mapped_bank(sampled_only=case == "sampled-only-palette")
    graph = document()
    if case == "mapped-bank-zero":
        render = graph.nodes["render"]
        for primary, auxiliary in (("mesh", "mesh_aux"), ("texture", "texture_aux")):
            render.inputs[primary], render.inputs[auxiliary] = render.inputs[auxiliary], render.inputs[primary]
        render.params["observed_image"] = ["0"]
    else:
        assert case == "initialization-frequency"
        graph.nodes["render"].frequency = "initialization"
    return graph


def write_graph(tmp_path, graph, name="source"):
    path = tmp_path / (name + ".nwgraph")
    path.write_text(compiler.emit_semantic_graph_text(graph), encoding="utf-8")
    return path


@pytest.mark.parametrize("case", [
    "proposed-neutral", "proposed-source", "proposed-source-edited", "mapped-bank-zero",
    "single-mapped-bank", "sampled-only-palette", "both-mapped-banks", "initialization-frequency",
])
def test_real_helper_admits_exact_sampled_sources_and_preserves_canonical_identity(native_helper, tmp_path, case):
    graph = positive_graph(case)
    source = SOURCES / (case + ".nwgraph") if case.startswith("proposed-") else write_graph(tmp_path, graph)
    checked = native(native_helper, "validate", source)
    assert checked.returncode == 0, checked.stdout + checked.stderr
    assert not json.loads(checked.stdout)["diagnostics"]
    identity = native(native_helper, "digest", source)
    assert identity.returncode == 0, identity.stdout + identity.stderr
    assert identity.stdout.strip() == graph.semantic_digest()
    # Studio's ordinary source writer retains distinct owned nodes even when
    # their recipes are equal. The NW-02 canonical command emits a semantic
    # snapshot, which is not the editor's editable-source serialization.
    saved = write_graph(tmp_path, graph, "roundtrip")
    replay = native(native_helper, "digest", saved)
    assert replay.returncode == 0 and replay.stdout == identity.stdout, replay.stdout + replay.stderr
    reopened = compiler.load_graph(saved)
    assert {name: (node.operator_key, node.frequency, node.residency, node.inputs)
            for name, node in reopened.nodes.items()} == {
        name: (node.operator_key, node.frequency, node.residency, node.inputs)
        for name, node in graph.nodes.items()}
    assert retained.read(reopened) == retained.read(graph)


def invalid_graph(case):
    graph = two_mapped_banks() if case in ("shared-map", "missing-texture-aux") else document()
    versions = {
        "old-renderer": ("render", "2.0.0"),
        "old-producer": ("retained_aux", "2.0.0"),
        "old-map": ("pattern", "1.0.0"),
        "old-sampled-assembly": ("house_aux", "1.0.0"),
        "old-ordinary-assembly": ("house", "1.0.0"),
        "old-fragments": ("fragments_aux", "1.0.0"),
        "unknown-producer-version": ("retained_aux", "3.0.1"),
        "unknown-renderer-version": ("render", "4.0.1"),
    }
    if case in versions:
        node, version = versions[case]
        graph.nodes[node].version = version
    elif case == "missing-map":
        graph.nodes["retained_aux"].inputs.pop("material_texture")
    elif case == "foreign-map-output":
        graph.nodes["retained_aux"].inputs["material_texture"] = ("pattern", "image")
    elif case == "foreign-map-type":
        graph.nodes["retained_aux"].inputs["material_texture"] = ("retained", "out")
    elif case == "foreign-mesh-type":
        graph.nodes["retained_aux"].inputs["mesh"] = ("fragments_aux", "out")
    elif case == "unknown-map-input":
        graph.nodes["pattern"].inputs["extra"] = ("house", "out")
    elif case == "extra-producer-input":
        graph.nodes["retained_aux"].inputs["texture"] = ("pattern", "out")
    elif case in ("map-frame", "producer-frame"):
        graph.nodes["pattern" if case == "map-frame" else "retained_aux"].frequency = "frame"
    elif case == "present-initialization":
        graph.nodes["present"].frequency = "initialization"
    elif case == "map-residency":
        graph.nodes["pattern"].residency = "gpu"
    elif case == "missing-texture-aux":
        graph.nodes["render"].inputs.pop("texture_aux")
        for name in ("retained_aux", "house_aux", "pattern"):
            del graph.nodes[name]
    elif case == "missing-mesh-aux":
        graph.nodes["render"].inputs.pop("mesh_aux")
        del graph.nodes["fragments_aux"]
    elif case == "no-sampled-source":
        graph.nodes["retained_aux"].version = "2.0.0"
        graph.nodes["retained_aux"].inputs.pop("material_texture")
        del graph.nodes["pattern"]
        palette = parameter(graph, "retained_aux", "materials")
        palette["version"] = 1
        palette["rows"][1] = {**palette["rows"][0], "id": 15704}
        set_parameter(graph, "retained_aux", "materials", palette)
    elif case == "shared-map":
        graph.nodes["retained"].inputs["material_texture"] = ("pattern", "out")
        del graph.nodes["pattern_0"]
    elif case == "shared-assembly":
        graph.nodes["retained_aux"].inputs["mesh"] = ("house", "out")
        del graph.nodes["house_aux"]
    elif case == "shared-producer":
        graph.nodes["render"].inputs["texture"] = ("retained_aux", "out")
        del graph.nodes["retained"], graph.nodes["house"]
    elif case == "shared-fragments":
        graph.nodes["render"].inputs["mesh_aux"] = ("fragments", "out")
        del graph.nodes["fragments_aux"]
    elif case in ("unused-map", "duplicate-present"):
        extra = deepcopy(graph.nodes["pattern" if case == "unused-map" else "present"])
        extra.node_id = "extra"
        graph.nodes[extra.node_id] = extra
    else:
        assert case == "disconnected-present"
        graph.nodes["present"].inputs.clear()
    return graph


@pytest.mark.parametrize("case,code", [pytest.param(case, code, id=case) for case, code in [
    ("old-renderer", "port_type_mismatch"), ("old-producer", "unknown_input_port"),
    ("old-map", "port_type_mismatch"), ("old-sampled-assembly", "port_type_mismatch"),
    ("old-ordinary-assembly", "port_type_mismatch"), ("old-fragments", "port_type_mismatch"),
    ("unknown-producer-version", "unknown_operator_version"), ("unknown-renderer-version", "unknown_operator_version"),
    ("missing-map", "missing_input_port"), ("foreign-map-output", "port_type_mismatch"),
    ("foreign-map-type", "port_type_mismatch"), ("foreign-mesh-type", "port_type_mismatch"),
    ("unknown-map-input", "unknown_input_port"), ("extra-producer-input", "unknown_input_port"),
    ("map-frame", "unsupported_frequency"), ("producer-frame", "unsupported_frequency"),
    ("present-initialization", "unsupported_frequency"),
    ("map-residency", "invalid_residency"),
    ("missing-texture-aux", "port_type_mismatch"), ("missing-mesh-aux", "port_type_mismatch"),
    ("no-sampled-source", "port_type_mismatch"), ("shared-map", "port_type_mismatch"),
    ("shared-assembly", "port_type_mismatch"), ("shared-producer", "port_type_mismatch"),
    ("shared-fragments", "port_type_mismatch"), ("unused-map", "port_type_mismatch"),
    ("disconnected-present", "missing_input_port"), ("duplicate-present", "port_type_mismatch"),
]])
def test_real_helper_rejects_sampled_version_port_and_ownership_errors(native_helper, tmp_path, case, code):
    # These are typed graph errors. Palette/recipe JSON semantics continue to
    # belong to the Python procedural compiler, as on prior retained versions.
    source = write_graph(tmp_path, invalid_graph(case), case)
    checked = native(native_helper, "validate", source)
    assert checked.returncode == 1, checked.stdout + checked.stderr
    assert code in {row["code"] for row in json.loads(checked.stdout)["diagnostics"]}
    identity = native(native_helper, "digest", source)
    assert identity.returncode != 0, identity.stdout + identity.stderr
    assert not identity.stdout.strip().startswith("sha256:v1:")


def test_real_studio_sampled_edit_save_reopen_restores_native_source_identity(native_helper, tmp_path):
    source = SOURCES / "proposed-source.nwgraph"
    edited = SOURCES / "proposed-source-edited.nwgraph"
    session = editor.GraphEditorSession.open(source)
    initial = native(native_helper, "digest", source)
    expected_edit = native(native_helper, "digest", edited)
    assert initial.returncode == expected_edit.returncode == 0
    assert session.semantic_digest_canonical and session.semantic_digest == initial.stdout.strip()
    original = session.parameter("pattern", "recipe")
    edit = document("proposed-source-edited").nodes["pattern"].params["recipe"]
    result = session.set_parameter("pattern", "recipe", edit)
    assert result.valid and session.semantic_digest_canonical
    assert session.semantic_digest == expected_edit.stdout.strip() != initial.stdout.strip()
    saved = session.save(tmp_path / "sampled-edit.nwgraph")
    assert native(native_helper, "validate", saved).returncode == 0
    reopened = editor.GraphEditorSession.open(saved)
    assert reopened.semantic_digest_canonical and reopened.semantic_digest == session.semantic_digest
    assert retained.read(reopened.document) == retained.read(document("proposed-source-edited"))
    assert session.set_parameter("pattern", "recipe", original).valid
    assert session.semantic_digest_canonical and session.semantic_digest == initial.stdout.strip()


def test_real_helper_preserves_old_canonical_field_and_source_goldens(native_helper, tmp_path):
    fields = native(native_helper, "field-digest")
    assert fields.returncode == 0
    assert json.loads(fields.stdout) == json.loads((ROOT / "fixtures/graphs/golden-field-digests.json").read_text())
    source = (ROOT / "fixtures/nw06/procedural_scene.nwgraph").read_text()
    old = tmp_path / "legacy-absent-settings.nwgraph"
    old.write_text("\n".join(line for line in source.splitlines() if not any(
        line.startswith(f"setting {name} ") for name in compiler.NW06_SETTING_BOUNDS)) + "\n", encoding="utf-8")
    identity = native(native_helper, "digest", old)
    assert identity.returncode == 0, identity.stdout + identity.stderr
    assert identity.stdout.strip() == "sha256:v1:c19a2092d5b9aa39ca5c2804f3953d1e0131160c3a9a89757f3972ba427d3bf8"
