"""Explicit NW-43 source correspondence. No film or physical acceptance."""
from hashlib import sha256
import json
import struct
import subprocess

from test_nw06_groups_delivery import GRAPHS, git_identity
import nw03_compiler as compiler
import nw06_retained as retained
import nw06_retained_geometry_recipe as recipe
import nwp_retained_geometry_recipe as raw


def test_exact_source_group_inputs_and_identity(monkeypatch):
    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST", raising=False)
    fixture = "source-two-group.nwgraph"
    git_identity(fixture, "d9c5360d8cc30ebd150b0ca36405178fb59319c8fc6b9967c698126f16a2db08")
    evidence = json.loads(git_identity("two-group-lit-spec.json",
        "db34746378dc74c6d9e6e37de7985f341b2a11d9ce43ebd5ea810ccd8cf80f89"))
    path = GRAPHS / fixture
    executable = compiler._ensure_nw02_digest_binary()
    assert executable is not None
    checked = subprocess.run([str(executable), "digest", str(path)], text=True, capture_output=True,
                             check=True, timeout=30)
    source = compiler.load_graph(path)
    assert source.semantic_identity().digest == checked.stdout.strip()
    program = retained.lower_program(source)
    assert len(program.resources) == 49 and sum(r.size_bytes for r in program.resources) == 60364952
    assert len(program.roots) == 12 and len(program.shaders) == 89
    assert sum(op.opcode == "init.dispatch" for op in program.initialization) == 48
    data = [p for p in program.parameters if p.type == recipe.TYPE]
    assert [len(p.value) for p in data] == [116936, 2744]
    assert [sha256(p.value).hexdigest() for p in data] == [
        "0057d140ff7a2839d0b51ffdba75f59cd2dabc882b5a8b5d81f31f2871e28eb3",
        "ae8e9d07f2c8f11fcffffa4249a07008e82080f815f0eb2866a1583b41c25f26"]
    groups = [raw.decode(p, static_group=True) for p in data]
    assert [len(g.tables["Placement"]) for g in groups] == [40,6]
    assert [len(g.tables["TriangleFace"]) for g in groups] == [
        row["triangles"] for row in evidence["geometry"]["source"]] == [5120,72]
    assert [len(g.tables["Step"]) for g in groups] == [364,21]
    assert [len(g.tables["Scale"]) for g in groups] == [7,3]
    assert any(words[1] == 0x32c00000 for words in groups[0].tables["Scale"])
    placements = json.loads(source.nodes["mesh"].params["recipe"][0])["placements"]
    for row, (_, first, count) in zip(placements, groups[0].tables["Placement"], strict=True):
        assert (row["prototype"], row["material"], len(row["steps"])) == (68,307,count)
        for j, step in enumerate(row["steps"]):
            srt = step["srt"]
            opcode, mask, index, zero = groups[0].tables["Step"][first+j]
            assert opcode == {"position_srt": 0, "uv_project": 5}[step["op"]] and mask == zero == 0
            assert groups[0].tables["Scale"][index] == struct.unpack("<3I", struct.pack("<3f", *srt[:3]))
            if srt[4] != 0:
                assert struct.unpack("<I", struct.pack("<f", srt[4]))[0] == 0x3eaa7efa
    assert [len(evidence["groups"][f"source:{tick}"]["controls"]) for tick in (85434,114782)] == [20,20]
