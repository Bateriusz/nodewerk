"""Versioned retained recipe admission through the real NW-02 source helper."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nw03_compiler as compiler

SOURCE = ROOT / "fixtures/nw06/retained-clothing/dual-receiver-fhd.nwgraph"
RENDERER = "nw.render.retained_passes"


@pytest.fixture(scope="module")
def native_helper():
    helper = compiler._ensure_nw02_digest_binary()
    if helper is None:
        pytest.fail("the real NW-02 retained source helper did not build")
    return helper


def native(helper, command, *args):
    return subprocess.run([str(helper), command, *map(str, args)], capture_output=True,
                          text=True, timeout=30, check=False)


def marked_source():
    return SOURCE.read_text(encoding="utf-8").replace(RENDERER + "@2.0.0", RENDERER + "@8.0.0", 1)


def test_recipe_renderer_native_registry_and_source_identity(native_helper, tmp_path, monkeypatch):
    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST", raising=False)
    with compiler._verified_nw02_executable(native_helper.resolve(), native_helper.parent.resolve()):
        catalog = native(native_helper, "registry")
        assert catalog.returncode == 0, catalog.stderr
        operators = json.loads(catalog.stdout)["operators"]
        old, = [row for row in operators if row["id"] == RENDERER and row["version"] == "2.0.0"]
        recipe, = [row for row in operators if row["id"] == RENDERER and row["version"] == "8.0.0"]
        assert {k: v for k, v in recipe.items() if k not in ("version", "contract_digest")} == {
            k: v for k, v in old.items() if k not in ("version", "contract_digest")}
        assert {row["version"] for row in operators if row["id"] == RENDERER} == {
            "1.0.0", "2.0.0", "3.0.0", "4.0.0", "5.0.0", "6.0.0", "7.0.0",
            "8.0.0", "9.0.0", "10.0.0", "11.0.0", "12.0.0", "13.0.0", "14.0.0",
            "15.0.0", "16.0.0",
        }
        marked = tmp_path / "marked.nwgraph"
        marked.write_text(marked_source(), encoding="utf-8")
        for path in (SOURCE, marked):
            checked = native(native_helper, "validate", path)
            assert checked.returncode == 0, checked.stdout + checked.stderr
            assert not json.loads(checked.stdout)["diagnostics"]
        old_id = native(native_helper, "digest", SOURCE)
        recipe_id = native(native_helper, "digest", marked)
        assert old_id.returncode == recipe_id.returncode == 0, old_id.stderr + recipe_id.stderr
        assert recipe_id.stdout.strip() != old_id.stdout.strip()


@pytest.mark.parametrize("before,after,code", [
    (RENDERER + "@8.0.0", RENDERER + "@999.0.0", "unknown_operator_version"),
    (RENDERER + "@8.0.0", RENDERER + "@14.0.0", "unknown_parameter"),
    ("nw.mesh.assembly@2.0.0", "nw.mesh.assembly@8.0.0", "unknown_operator_version"),
    ("nw.mesh.assembly@2.0.0", "nw.mesh.assembly@1.0.0", "port_type_mismatch"),
    ("nw.mesh.fragments@2.0.0", "nw.mesh.fragments@1.0.0", "port_type_mismatch"),
    ("nw.texture.render_once@2.0.0", "nw.texture.render_once@1.0.0", "port_type_mismatch"),
    ("input mesh fragments.out", "input mesh house.out", "port_type_mismatch"),
    ("input texture retained.out", "input texture retained.image", "port_type_mismatch"),
    ("input mesh house_aux.out", "input mesh house.out", "port_type_mismatch"),
    ("input mesh_aux fragments_aux.out", "input mesh_aux fragments.out", "port_type_mismatch"),
    ("input texture_aux retained_aux.out", "input texture_aux retained.out", "port_type_mismatch"),
    ("  input mesh_aux fragments_aux.out\n", "", "port_type_mismatch"),
], ids=["reserved-version", "foreign-renderer-contract", "foreign-version", "legacy-assembly", "legacy-fragments", "legacy-producer",
        "foreign-mesh", "foreign-port", "shared-assembly", "shared-fragments", "shared-producer", "incomplete-pair"])
def test_recipe_renderer_native_rejects_source_role_mutations(native_helper, tmp_path, before, after, code):
    source = marked_source()
    assert before in source
    source = source.replace(before, after, 1)
    if after == "nw.texture.render_once@1.0.0":
        # Remove the v2-only field from that producer to reach the edge check.
        curve = next(line for line in source.splitlines(keepends=True) if line.startswith("  param rgb_curve"))
        source = source.replace(curve, "", 1)
    invalid = tmp_path / "malformed.nwgraph"
    invalid.write_text(source, encoding="utf-8")
    checked = native(native_helper, "validate", invalid)
    assert checked.returncode == 1, checked.stdout + checked.stderr
    assert code in {row["code"] for row in json.loads(checked.stdout)["diagnostics"]}
