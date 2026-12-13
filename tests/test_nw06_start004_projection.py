"""Source-only NW-44 clock, authoring, and compiled-program selection controls."""

from copy import deepcopy
from dataclasses import replace
from fractions import Fraction
from hashlib import sha1, sha256
import json
from pathlib import Path
import re
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]

import nw03_compiler as compiler
import nw06_raster as raster
import nw08_editor as editor
import nw20_composition as composition
import nw20_whole_film as whole
import start004_projection_native as historical_proof


SAMPLE = ROOT / "samples/candytron"
FIXTURE = ROOT / "fixtures/whole_film/candytron-start004-raster"
NAME = "start004-projection.nwgraph"
FIELD = "projection_translation_track"
PEERS = {
    "blau_raum_fx0.nwgraph", "blau_raum_fx8.nwgraph", "blau_raum_fx8_2.nwgraph", "blau_raum_fx9.nwgraph",
    "blau_raum_fxs.nwgraph", "bunt.nwgraph", "neutral-clock.song.json", "rotate_josie_fx.nwgraph",
    "start.nwgraph", "start003.nwgraph", "start01.nwgraph", "start02.nwgraph",
    "walk_scene_fx1.nwgraph", "walk_scene_fx2.nwgraph",
}
MASTER = "candytron.nwgraph"
STOCK = "start004.nwgraph"
TARGETS = {"clip_02", "clip_08", "clip_11"}
# Independently prescribed source master range, child origin and original beat bounds.
CUTS = (
    (174542, 523625, 0, 0x080000, 0x180000),
    (1858595, 1876322, 349083, 0x553000, 0x560000),
    (1907685, 1919957, 366810, 0x577000, 0x580000),
)
DURATION = 379082
MAX_CANDIDATE = 1 << 20
SOURCE_COMMIT = "36c29016f85bb150cdd8e0b1576df3211851ca7e"
SOURCE_TREE = "bd8472120bdc6277427c98033891ba1f74a2e1eb"
SOURCE_DIRECTORY = "samples/candytron"
ADMITTED_REFERENCE = ROOT / "fixtures/nw06/raster-lighting/source-room-linked.nwgraph"
ADMITTED_BYTES = 228651
ADMITTED_SHA256 = "c60926656921fc80d2e819bbb79e34fc5c106e07cff4b736eb1c30d315d045f1"
SPATIAL_REFERENCE = ROOT / "fixtures/nw06/raster-spatial/source-filter.nwgraph"
SPATIAL_BYTES = 229132
SPATIAL_SHA256 = "c2f42ac2d87b3310d156be065af23f122b3bba30c62d837f4244d61b2074fa9d"
LIVE_BYTES = 229136
LIVE_SHA256 = "168adfbb4a36140a6b7a5280df357a7a38ed7e74a41a1398f0b50d644b8f7617"


def document():
    return compiler.load_graph(FIXTURE / NAME)


def pinned_source():
    def git(*args):
        # An absent historical object is a failure, not permission to trust
        # the current worktree or a manifest resealed with that worktree.
        return subprocess.check_output(
            ["git", "--no-replace-objects", "-C", str(ROOT), *args], timeout=15)

    assert git("rev-parse", "--verify", f"{SOURCE_COMMIT}^{{tree}}").strip() == SOURCE_TREE.encode()
    requested = {f"{SOURCE_DIRECTORY}/{name}" for name in PEERS | {MASTER, STOCK}}
    records = git("ls-tree", "-z", "-l", SOURCE_TREE, "--", *sorted(requested))
    authority, blobs = {}, {}
    seen = set()
    for line in records.rstrip(b"\0").split(b"\0"):
        info, raw_path = line.split(b"\t", 1)
        path = raw_path.decode("ascii")
        mode, kind, blob, length = info.decode("ascii").split()
        assert path in requested and path not in seen and (mode, kind) == ("100644", "blob")
        seen.add(path)
        length = int(length)
        assert 0 < length <= 224600 and re.fullmatch("[0-9a-f]{40}", blob)
        raw = git("cat-file", "blob", blob)
        assert len(raw) == length and sha1(f"blob {length}\0".encode() + raw).hexdigest() == blob
        name = path.rsplit("/", 1)[1]
        authority[name] = {"bytes": length, "blob": blob, "sha256": sha256(raw).hexdigest()}
        blobs[name] = raw
    assert seen == requested and sum(authority[name]["bytes"] for name in PEERS) == 590826
    return authority, blobs


def source_bytes():
    with (FIXTURE / "source-authority.json").open("rb") as stream:
        raw_manifest = stream.read(4097)
    assert len(raw_manifest) <= 4096
    manifest = json.loads(raw_manifest)
    authority, pinned = pinned_source()
    assert manifest == {"main": SOURCE_COMMIT, "tree": SOURCE_TREE, "inputs": authority}, (
        "staging manifest differs from independently pinned Git source")
    historic = historical_proof.historical_v3_source()
    assert len(historic) == LIVE_BYTES and sha256(historic).hexdigest() == LIVE_SHA256
    for fixture, size, digest in ((ADMITTED_REFERENCE, ADMITTED_BYTES, ADMITTED_SHA256),
                                   (SPATIAL_REFERENCE, SPATIAL_BYTES, SPATIAL_SHA256)):
        assert fixture.is_file() and not fixture.is_symlink() and fixture.resolve().parent == fixture.parent.resolve()
        with fixture.open("rb") as stream:
            reference = stream.read(size + 1)
        assert len(reference) == size and sha256(reference).hexdigest() == digest
    assert reference.replace(b"setting nw06_output_height 48\n", b"setting nw06_output_height 1080\n").replace(
        b"setting nw06_output_width 64\n", b"setting nw06_output_width 1920\n") == historic
    for name in authority.keys() - {STOCK}:
        path = SAMPLE / name
        assert path.is_file() and not path.is_symlink() and path.resolve().parent == SAMPLE
        with path.open("rb") as stream:
            raw = stream.read(authority[name]["bytes"] + 1)
        assert raw == pinned[name], f"checkout peer differs from independently pinned Git source: {name}"
    # Historical Spline 11 remains owned by the original SDF blob, not live STOCK.
    return pinned


def stage(folder, original):
    assert folder.is_dir() and not any(folder.iterdir())
    fixture = FIXTURE / NAME
    assert fixture.is_file() and not fixture.is_symlink() and fixture.resolve().parent == FIXTURE
    with fixture.open("rb") as stream:
        candidate = stream.read(MAX_CANDIDATE + 1)
    assert len(candidate) <= MAX_CANDIDATE
    text = original[MASTER].decode("utf-8")
    # Work on the authenticated original bytes and change only three exact param lines.
    changed, count = re.subn(r'(?m)^  param production "start004\.nwgraph"$',
                             f'  param production "{NAME}"', text)
    assert count == 3 and len(changed.encode()) <= 8192
    for name, raw in {**{name: original[name] for name in PEERS}, NAME: candidate, MASTER: changed.encode()}.items():
        with (folder / name).open("xb") as output:
            output.write(raw)
    staged = tuple(folder.iterdir())
    assert {f.name for f in staged} == PEERS | {MASTER, NAME} and len(staged) == 16
    assert sum(f.stat().st_size for f in staged) <= 1647594
    assert all(f.is_file() and not f.is_symlink() and f.resolve().parent == folder for f in staged)
    return folder / MASTER


def track(doc):
    return json.loads(doc.nodes["text_material"].params[FIELD][0])


def store_track(doc, data, node="text_material"):
    doc.nodes[node].params[FIELD] = [json.dumps(data, separators=(",", ":"))]


def source_phase(tick, cuts=CUTS):
    for master_begin, master_end, local_begin, lo, hi in cuts:
        if local_begin <= tick < local_begin + master_end - master_begin:
            master = master_begin + tick - local_begin
            sample = (master * 147) // 160
            beat = (sample * 65536) // 20045
            return (beat - lo) * 65536 // (hi - lo)
    return None


def signed_x(phase):
    return 32750 if phase is None else 32750 - round(Fraction(100097 * phase, 65536))


def test_source_recipes_and_late_layer_are_exact():
    original = source_bytes()
    doc = document()
    stock, diagnostics = compiler.parse_graph_text(original[STOCK].decode("utf-8"), source_name="historical " + STOCK)
    assert stock is not None and not diagnostics
    donor = compiler.load_graph(SAMPLE / "bunt.nwgraph")
    assert sha256(original[STOCK]).hexdigest() == "48864d448e0d44cf677b56dce2016ace6df8e614b4d45198616d20e39eda60e4"
    assert sha256(original["bunt.nwgraph"]).hexdigest() == "e34fd960603753e070ab716ea3385ce8857b45365f564dcc513aac4853f44e68"
    for name in ("box", "smooth", "mesh_gpu", "glow", "glow_gpu", "digits", "digits_gpu",
                 "camera", "glow_material"):
        assert doc.nodes[name].params == donor.nodes[name].params
        assert doc.nodes[name].inputs == donor.nodes[name].inputs
    assert {k: v for k, v in doc.nodes["text_material"].params.items() if k != FIELD} == donor.nodes["text_material"].params
    assert json.loads(doc.nodes["render"].params["screen_layers"][0]) == json.loads(stock.nodes["film"].params["production"][0])["screen_layers"]
    scene = raster.read(doc)
    assert scene.viewport == (240, 0, 1440, 1080)
    assert len(scene.stages) == 3 and not any("x_scale_track" in row for row in scene.stages)
    for tick in (87270, 353514, 369877):
        assert scene.layers[0].codes(tick) == (248, 248, 249)
    for tick in (174541, 357946, 372946):
        assert scene.layers[0].codes(tick) == (235, 240, 250)

    # Retain the exact old point-only -> mixed-v2 lighting proof independently.
    mixed = compiler.load_graph(ADMITTED_REFERENCE)
    expected = deepcopy(doc)
    expected.nodes["point"].params["position"] = ["3.407501220703125", "4.40447998046875", "-0.3730371594429016"]
    expected.nodes["render"].version = "2.0.0"
    expected.nodes["render"].inputs["light_aux"] = ("directional", "out")
    expected.nodes["directional"] = compiler.GraphNode(
        "directional", "nw.light.directional", "2.0.0", "frame", "cpu", params={
            "ambient": ["0.99609375", "0.30859375", "0.23046875"],
            "amplitude": ["0.4403076171875"],
            "color": ["0.4765625", "0.7265625", "0.5390625"],
            "direction": ["-0.41798311114990094", "-0.8343355584419623", "-0.359408256322512"],
        })
    for field in ("schema_version", "profile_id", "requirements_digest", "settings", "layout", "nodes"):
        assert getattr(mixed, field) == getattr(expected, field)
    # Compare the separate historical v3 adoption against its frozen bytes.
    live, diagnostics = compiler.parse_graph_text(historical_proof.historical_v3_source().decode("utf-8"))
    assert not diagnostics
    recipe_path = ROOT / "fixtures/nw06/raster-spatial/source-recipe.json"
    recipe_bytes = recipe_path.read_bytes()
    assert (len(recipe_bytes), sha256(recipe_bytes).hexdigest()) == (
        1456, "a1a1eff29b1c186b7a785d4525462187cb816d7f174d0ad65a35846cac92ba53")
    recipe = json.loads(recipe_bytes)
    assert json.loads(live.nodes["render"].params["rgb_filter"][0]) == recipe
    expected.nodes["render"].version = "3.0.0"
    expected.nodes["render"].params["rgb_filter"] = list(live.nodes["render"].params["rgb_filter"])
    for field in ("schema_version", "profile_id", "requirements_digest", "settings", "layout", "nodes"):
        assert getattr(live, field) == getattr(expected, field)


@pytest.mark.parametrize("change", [
    "bad_version", "bool_version", "bad_pass", "bad_stage", "unknown_key", "repeated_window", "unsorted",
    "overlap", "shorter", "wrong_origin", "wide_clock", "overflow", "width", "negative", "bool_tick",
    "pass_zero", "normal", "not_add", "duplicate_key", "null",
])
def test_track_admission_fails_closed(change):
    doc = document()
    raw = track(doc)
    rows = raw["windows"]
    if change in {"bad_version", "bool_version", "bad_pass", "bad_stage", "unknown_key"}:
        key, value = {
            "bad_version": ("version", 1), "bool_version": ("version", True),
            "bad_pass": ("pass", 0), "bad_stage": ("stage", 1), "unknown_key": ("axis", "y"),
        }[change]
        raw[key] = value
    elif change == "repeated_window": rows += rows[:1]
    elif change == "unsorted": rows.reverse()
    elif change in {"overlap", "shorter", "wrong_origin", "wide_clock", "overflow", "width", "negative", "bool_tick"}:
        row, key, value = {
            "overlap": (1, "local_begin", 349082), "shorter": (0, "local_end", 349082),
            "wrong_origin": (1, "master_begin", 1858594), "wide_clock": (0, "master_begin", 1 << 30),
            "overflow": (0, "master_begin", 1 << 32), "width": (0, "cut_end_q16", 0x180001),
            "negative": (0, "cut_begin_q16", -1), "bool_tick": (0, "local_begin", False),
        }[change]
        rows[row][key] = value
    elif change == "normal": doc.nodes["text_material"].params["coordinates"] = ["camera_normal"]
    elif change == "not_add": doc.nodes["text_material"].params["blend"] = ["replace"]
    elif change == "null": raw = None
    elif change == "pass_zero": store_track(doc, raw, "glow_material")
    store_track(doc, raw)
    if change == "duplicate_key":
        doc.nodes["text_material"].params[FIELD] = [json.dumps(raw)[:-1] + ', "version": 1}']
    with pytest.raises(ValueError, match=FIELD):
        raster.read(doc)


def control_vertex(leaf):
    return next(s.generated.hlsl for s in leaf.shaders
                if s.generated.entry_point == "RasterVS" and "ProjectionTranslationX" in s.generated.hlsl)


def test_only_pass1_vertex_role_consumes_bound_tick_and_preserves_yz():
    source = document()
    # Use deliberately different authored Y/Z to distinguish them from the reset X.
    source.nodes["text_material"].params["uv_translation"] = ["0.499725341796875", ".25", "-.125"]
    static = deepcopy(source)
    del static.nodes["text_material"].params[FIELD]
    actual, baseline = raster.lower_program(source), raster.lower_program(static)
    for field in ("resources", "parameters", "roots", "initialization", "frame_body", "duration"):
        assert getattr(actual, field) == getattr(baseline, field)
    changed = [(a.shader_id, a.generated.target) for a, b in zip(actual.shaders, baseline.shaders, strict=True) if a != b]
    assert changed == [(26, "vs_6_0")]
    vs = control_vertex(actual)
    static_vs = baseline.shaders[25].generated.hlsl
    assert re.search(r"outv\.uv1=.*\+float3\(ProjectionTranslationX\(Tick\),asfloat\(0x3e800000u\),asfloat\(0xbe000000u\)\)\)\.xy;", vs)
    assert "uint tick=min(Tick,379082u);" in vs and "ProjectionTranslationX(tick)" not in vs
    assert "float2 uv1:TEXCOORD1;" in vs
    assert next(x for x in vs.splitlines() if "outv.uv0=" in x) == next(x for x in static_vs.splitlines() if "outv.uv0=" in x)
    ps1 = actual.shaders[26].generated.hlsl
    assert "Buffer<uint> Image:register(t1);" in ps1 and "uv=input.uv1;" in ps1
    assert "wrapped=uv-floor(uv)" in ps1  # sampler wrapping is not phase clamping


def test_editable_studio_roundtrip_with_real_digest(tmp_path, monkeypatch):
    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST", raising=False)
    digest = compiler._ensure_nw02_digest_binary()
    if digest is None and compiler._nw02_digest_compiler() is None:
        pytest.skip("real editable roundtrip needs the C++20 NW02 source verifier")
    assert digest is not None
    with compiler._verified_nw02_executable(digest.resolve(), digest.parent.resolve()):
        session = editor.GraphEditorSession.open(FIXTURE / NAME)
        assert session.semantic_digest_canonical
        initial = session.semantic_digest
        gap = json.loads(session.parameter("text_material", FIELD)[0])
        del gap["windows"][1]
        assert session.set_parameter("text_material", FIELD, [json.dumps(gap)]).valid
        reopened = editor.GraphEditorSession.open(session.save(tmp_path / "neutral-start004-gap.nwgraph"))
        assert reopened.semantic_digest_canonical
        assert reopened.semantic_digest == session.semantic_digest != initial
        assert raster.read(reopened.document) == raster.read(session.document)
        assert len(raster.read(reopened.document).passes[1][FIELD].windows) == 2


def _helper(vs):
    return vs[vs.index("float ProjectionCutX("):vs.index("struct RasterVertex")]


def test_emitted_scalar_clock_against_independent_full_lattice(tmp_path):
    # Run only the uint/signed scalar helper verbatim as portable C++; no shader
    # compilation, UV/readback, graphics API, renderer, or device is exercised.
    cxx = compiler._nw02_digest_compiler()
    if not cxx:
        pytest.skip("the scalar helper test requires a C++20 compiler")
    doc = document()
    raw = track(doc)
    del raw["windows"][1]
    store_track(doc, raw)
    path = tmp_path / "projection-clock.cpp"
    path.write_text(
        "#include <bit>\n#include <cstdint>\n#include <cstdio>\n"
        "using uint=std::uint32_t;\nfloat asfloat(uint n){return std::bit_cast<float>(n);}\n"
        + _helper(control_vertex(raster.lower_program(document())))
        + "namespace gap {\n" + _helper(control_vertex(raster.lower_program(doc))) + "}\n"
        + 'void emit(float x){std::printf("%d\\n",int(x*65536.f));}\n'
        + "int main(){for(uint t=0;t<379082u;++t)emit(ProjectionTranslationX(t));"
          "emit(gap::ProjectionTranslationX(87270u));emit(gap::ProjectionTranslationX(353514u));"
          "emit(gap::ProjectionTranslationX(87270u));return 0;}\n",
        encoding="utf-8",
    )
    exe = tmp_path / "projection-clock.exe"
    # nw02 helper supports the same compiler flags and keeps object files here.
    assert compiler._compile_nw02_digest_binary(cxx, [path], exe, cwd=tmp_path)
    out = subprocess.check_output([exe], timeout=15)
    actual = tuple(map(int, out.splitlines()))
    want = tuple(signed_x(source_phase(t)) for t in range(DURATION))
    assert actual[:DURATION] == want
    assert actual[DURATION:] == (want[87270], 32750, want[87270])
    assert [signed_x(p) for p in (0, 1, 32768, 65535)] == [32750, 32748, -17298, -67345]
    # Simulate the existing standalone duration rule before consuming the local Tick.
    assert [source_phase(t % DURATION) for t in (349082, 349083, 366809, 366810, 379081, 379082)] == [
        65535, 1, 65531, 1, 65528, 0,
    ]
    sample_split = lambda t, master, local: (master - local) * 147 // 160 + t * 147 // 160
    assert sample_split(349084, 1858595, 349083) == 1707584 != 1858596 * 147 // 160
    assert sample_split(366810, 1907685, 366810) == 1752684 != 1907685 * 147 // 160
    a = Fraction(-1, 8) + Fraction(want[174541], 65536)
    assert a < 0 and a + 1 != a and (a + 1) % 1 == a % 1
    assert want[174541] not in {32750, 32750 + want[174541], 65500 - want[174541]}
    assert source_phase(261812) != source_phase(87270)  # master clock misread as child clock
    for begin, right, local, lo, hi in CUTS:
        excluded = (right * 147 // 160 * 65536 // 20045 - lo) * 65536 // (hi - lo)
        assert excluded == 65536  # analytic right bound only, not a rendered phase
    wrong_split = (1752684 * 65536 // 20045 - 0x577000) * 65536 // 0x9000
    assert (wrong_split, max(0, wrong_split), source_phase(366810)) == (-6, 0, 1)


def test_stock_bunt_hlsl_and_role_inventory_unchanged():
    leaf = raster.lower_program(compiler.load_graph(SAMPLE / "bunt.nwgraph"))
    roles = [(x.shader_id, x.root_signature_id, x.generated.entry_point, x.generated.family,
              x.generated.target, x.generated.hlsl_sha256) for x in leaf.shaders]
    # Independently emitted from the exact pre-change main modules, not derived
    # from the opt-in generator invocation under test.
    assert sha256(json.dumps(roles, separators=(",", ":")).encode()).hexdigest() == (
        "238ac12c5d417ada3661f1d34b321391fc5fbc9e07fe3f2f03078106ecd62891")
    assert leaf.shaders[23].generated.hlsl == leaf.shaders[25].generated.hlsl


def _values(op):
    return tuple(o.value for o in op.operands)


def test_linked_companion_uses_real_compiler_route_and_preserves_stock_peers(tmp_path):
    original = source_bytes()
    historical = (FIXTURE / NAME).read_bytes()
    admitted = ADMITTED_REFERENCE.read_bytes()
    historical_alias = tmp_path / "historical-alias"
    historical_alias.mkdir()
    old_alias_path = stage(historical_alias.resolve(), original)

    def companion(folder, child_name, child, master):
        folder.mkdir()
        rows = {**{name: original[name] for name in PEERS}, child_name: child, MASTER: master}
        assert len(rows) == 16 and set(rows) == PEERS | {child_name, MASTER}
        assert sum(map(len, rows.values())) <= 1647594
        for name, raw in rows.items():
            (folder / name).write_bytes(raw)
        return folder / MASTER

    old_real_path = companion(tmp_path / "historical-real", STOCK, historical, original[MASTER])
    new_alias_path = companion(tmp_path / "mixed-alias", NAME, admitted, old_alias_path.read_bytes())
    new_real_path = companion(tmp_path / "mixed-real", STOCK, admitted, original[MASTER])
    assert (SAMPLE / MASTER).read_bytes() == original[MASTER]
    current = historical_proof.historical_v3_source()
    live_path = companion(tmp_path / "spatial-real", STOCK, current, original[MASTER])
    current_alias_path = companion(tmp_path / "spatial-alias", NAME, current, old_alias_path.read_bytes())
    programs, films = [], []
    for alias_path, real_path, child in ((old_alias_path, old_real_path, historical),
                                         (new_alias_path, new_real_path, admitted),
                                         (current_alias_path, live_path, current)):
        doc = compiler.load_graph(alias_path)
        untouched = compiler.load_graph(real_path)
        assert {k for k in doc.nodes if doc.nodes[k] != untouched.nodes[k]} == TARGETS
        for key in TARGETS:
            old, new = untouched.nodes[key], deepcopy(doc.nodes[key])
            assert new.params["production"] == [NAME]
            new.params["production"] = [STOCK]
            assert new == old
        sources, real_sources = [], []
        film = composition.read(doc, observe_source=sources.append)
        baseline = composition.read(untouched, observe_source=real_sources.append)
        assert film.score == baseline.score and film.score_end == film.end == 4712621
        assert sha256(film.score).hexdigest() == "63f1da31492c6f4bae415df090bfdd55fb3c0c82fc4f6eccdc3d4d1ee0c5e023"
        assert film.titles == baseline.titles == () and film.credit == baseline.credit is None
        for dependencies, child_name in ((sources, NAME), (real_sources, STOCK)):
            assert len(dependencies) == 15 and {dep.name for dep in dependencies} == PEERS | {child_name}
            for dep in dependencies:
                raw = child if dep.name == child_name else original[dep.name]
                assert (dep.size, dep.sha256) == (len(raw), sha256(raw).hexdigest())
        assert tuple(a for a in film.clips if a.node not in TARGETS) == tuple(a for a in baseline.clips if a.node not in TARGETS)
        assert [(a.start, a.end, a.local_start) for a in film.clips if a.node in TARGETS] == [row[:3] for row in CUTS]
        extent = (1920, 1080)
        program = whole.lower_program(doc, film, whole.overlay_atlas(film, extent), extent)
        # Compare each alias with its source-matched real-name program. The old
        # fixtures remain historical after the live child adopts the v3 filter.
        assert whole.lower_program(untouched, baseline, whole.overlay_atlas(baseline, extent), extent) == program
        programs.append(program)
        films.append(film)

    old_program, new_program, current_program = programs
    assert [a == b for a, b in zip(old_program, new_program, strict=True)] == [True, True, True, True, True, False, True]
    assert len(old_program[5]) == len(new_program[5]) == 105
    hlsl_hashes = {52: "fdd9daafb029a37e1a0c3ff5531658857264f9483820e8e64174a5f303c2edb6",
                   54: "de2442c8b7d63fa1601b7276b5d53ae5722b74a5c8b21a4d6cbeea0ae62a92be"}
    for slot, (old, new) in enumerate(zip(old_program[5], new_program[5], strict=True), 1):
        if not 29 <= slot <= 56:
            assert new == old
            continue
        assert new.root_node_ids == tuple(sorted((*old.root_node_ids, "directional")))
        if slot in hlsl_hashes:
            assert old.entry_point == new.entry_point == "RasterVS"
            assert new.hlsl != old.hlsl and new.hlsl_sha256 == hlsl_hashes[slot]
        else:
            assert new.hlsl == old.hlsl
        assert replace(new, hlsl=old.hlsl, root_node_ids=old.root_node_ids) == old
    assert films[0].score == films[1].score
    assert tuple(c for c in films[0].clips if c.node not in TARGETS) == tuple(c for c in films[1].clips if c.node not in TARGETS)
    assert [(c.start, c.end, c.local_start) for c in films[0].clips] == [(c.start, c.end, c.local_start) for c in films[1].clips]
    resources, params, init, frame, selected, shaders, _ = current_program
    assert (len(shaders), len(resources), len(whole.program_roots(selected)), len(init), len(frame)) == (111, 44, 20, 337, 541)
    assert [(r.width, r.height, r.size_bytes) for r in resources
            if r.pass_family == "compute.nw06.raster_spatial"] == [(128, 64, 32768)] * 2
    old_keys = {(s.hlsl_sha256, s.entry_point, s.target) for s in new_program[5]}
    unchanged = [i for i, s in enumerate(shaders, 1) if (s.hlsl_sha256, s.entry_point, s.target) in old_keys]
    assert len(unchanged) == 104
    assert [i for i in range(1, len(shaders) + 1) if i not in unchanged] == list(range(56, 63))
    assert [s.entry_point for s in shaders[55:62]] == [
        "RasterSpatialSeedCS", *("RasterSpatialTapCS",) * 5, "RasterOutputCS"]
    assert films[2].score == films[1].score
    assert tuple(c for c in films[2].clips if c.node not in TARGETS) == tuple(c for c in films[1].clips if c.node not in TARGETS)
    assert [(c.start, c.end, c.local_start) for c in films[2].clips] == [(c.start, c.end, c.local_start) for c in films[1].clips]

    for film, program in zip(films, programs, strict=True):
        resources, params, init, frame, roots, shaders, _ = program
        assert (params[0].parameter_id, params[0].name, params[0].type, params[0].value) == (1, "time", "uint", bytes(4))
        assert resources[0].resource_id == 1
        gpu_roots = {root.root_signature_id: root for root in roots}
        vs_ids = {i for i, s in enumerate(shaders, 1)
                  if s.entry_point == "RasterVS" and "ProjectionTranslationX" in s.hlsl}
        assert len(vs_ids) == 1
        vs_id, = vs_ids
        assert vs_id == 54
        ps_id, root_id = next((_values(op)[1], _values(op)[2]) for op in init
                              if op.opcode == "init.create_graphics_pipeline_state" and _values(op)[0] == vs_id)
        assert ps_id == 55
        assert shaders[ps_id - 1].entry_point == "RasterPS"
        assert "Buffer<uint> Image:register(t1);" in shaders[ps_id - 1].hlsl
        assert "uv=input.uv1;" in shaders[ps_id - 1].hlsl
        assert [(b.usage, b.slot) for b in gpu_roots[root_id].bindings if b.name == "time"] == [("cbv", 0)]

        cues = [(i, _values(op)) for i, op in enumerate(frame) if op.opcode == "frame.select_cue"]
        assert len(cues) == len(film.clips) == 20
        assert [c[1] for c in cues] == [(c.start, c.end, c.local_start) for c in film.clips]
        for j, (i, (begin, end, local)) in enumerate(cues):
            limit = cues[j + 1][0] if j + 1 < len(cues) else len(frame)
            body = frame[i + 1:limit]
            cut = next((row for row in CUTS if row[:3] == (begin, end, local)), None)
            tracked = [k for k, op in enumerate(body)
                       if op.opcode == "frame.set_graphics_pipeline" and _values(op) == (vs_id,)]
            if not cut:
                assert not tracked
                continue
            at, = tracked
            assert body[0].opcode == "frame.set_timeline" and _values(body[0]) == (1, 0)
            assert any(op.opcode == "frame.set_graphics_root_signature" and _values(op) == (root_id,) for op in body[:at])
            assert any(op.opcode == "frame.set_graphics_root_constants" and _values(op) == (0, 1, 1) for op in body[:at])
            boundary = next(k for k, op in enumerate(body) if op.opcode == "frame.global_clock")
            assert boundary > at
            assert any(op.opcode == "frame.set_root_constants" and _values(op) == (0, 1, 1)
                       for op in body[at:boundary])
        for right, neighbor in ((523625, "clip_03"), (1876322, "clip_09"), (1919957, "clip_12")):
            assert next(c.node for c in film.clips if c.start <= right < c.end) == neighbor

def test_jointly_resealed_equal_length_peer_fails_independent_git_authority(tmp_path, monkeypatch):
    original = source_bytes()
    published = json.loads((FIXTURE / "source-authority.json").read_bytes())
    admitted = ADMITTED_REFERENCE.read_bytes()
    current = historical_proof.historical_v3_source()
    spatial = SPATIAL_REFERENCE.read_bytes()
    historical = (FIXTURE / NAME).read_bytes()
    sample = tmp_path / "mutable-sample"
    fixture = tmp_path / "mutable-fixture"
    sample.mkdir()
    fixture.mkdir()
    name = "start003.nwgraph"
    raw = original[name]
    changed = raw.replace(b"layout film 880 270", b"layout film 881 270", 1)
    assert len(changed) == len(raw) and changed != raw
    # This is still a valid document, with a harmless-looking layout change.
    assert compiler.parse_graph_text(changed.decode("utf-8"))[0] is not None
    for peer, data in original.items():
        (sample / peer).write_bytes(current if peer == STOCK else changed if peer == name else data)
    (fixture / NAME).write_bytes(historical)
    reference = tmp_path / "admitted-reference.nwgraph"
    reference.write_bytes(admitted)
    spatial_reference = tmp_path / "spatial-reference.nwgraph"
    spatial_reference.write_bytes(spatial)
    manifest_path = fixture / "source-authority.json"
    manifest_path.write_text(json.dumps(published), encoding="utf-8")
    monkeypatch.setattr(sys.modules[__name__], "SAMPLE", sample)
    monkeypatch.setattr(sys.modules[__name__], "FIXTURE", fixture)
    monkeypatch.setattr(sys.modules[__name__], "ADMITTED_REFERENCE", reference)
    monkeypatch.setattr(sys.modules[__name__], "SPATIAL_REFERENCE", spatial_reference)
    with pytest.raises(AssertionError, match="checkout peer differs.*start003"):
        source_bytes()
    published["inputs"][name].update({
        "sha256": sha256(changed).hexdigest(),
        "blob": sha1(f"blob {len(changed)}\0".encode() + changed).hexdigest(),
    })
    manifest_path.write_text(json.dumps(published), encoding="utf-8")
    with pytest.raises(AssertionError, match="manifest differs from independently pinned Git source"):
        source_bytes()


def adjust_cue_length(doc, node, offset):
    params = doc.nodes[node].params
    params["duration"] = [str(int(params["duration"][0]) + offset)]


@pytest.mark.parametrize(("change", "intersection"), [
    ("offset", r"\[349084,366810\)"),
    ("tail", r"\[366810,366811\)"),
    ("translated", r"\[349083,366810\)"),
])
def test_ordinary_linker_rejects_every_misaligned_active_projection_intersection(tmp_path, change, intersection):
    path = stage(tmp_path.resolve(), source_bytes())
    doc = compiler.load_graph(path)
    if change == "offset":
        # Sol's original reproduction: p=6 instead of p=1 at the opening,
        # and the final cue tick crosses into the next track interval.
        doc.nodes["clip_08"].params["local_start"] = ["349084"]
    elif change == "tail":
        # The first interval remains aligned; only its added last tick is
        # inside the next track interval. Checking only the start misses it.
        adjust_cue_length(doc, "clip_08", 1)
        adjust_cue_length(doc, "clip_09", -1)
    else:
        adjust_cue_length(doc, "clip_07", 1)
        adjust_cue_length(doc, "clip_09", -1)
    path.write_text(editor.emit_graph_text(doc), encoding="utf-8")
    doc = compiler.load_graph(path)
    film = composition.read(doc)
    cue = next(c for c in film.clips if c.node == "clip_08")
    local_end = cue.local_start + cue.end - cue.start
    if change == "offset":
        assert (cue.start, cue.end, cue.local_start, local_end) == (1858595, 1876322, 349084, 366811)
        assert (source_phase(349083), source_phase(349084), source_phase(local_end - 1)) == (1, 6, 1)
    elif change == "tail":
        assert (cue.start, cue.end, cue.local_start, local_end) == (1858595, 1876323, 349083, 366811)
    else:
        assert (cue.start, cue.end, cue.local_start, local_end) == (1858596, 1876323, 349083, 366810)
    extent = (1920, 1080)
    with pytest.raises(ValueError, match=r"linked raster projection clock origin mismatch for clip_08.*" + intersection):
        whole.lower_program(doc, film, whole.overlay_atlas(film, extent), extent)


def test_ordinary_linker_allows_translated_cue_in_exact_neutral_gap(tmp_path):
    path = stage(tmp_path.resolve(), source_bytes())
    leaf_path = path.with_name(NAME)
    leaf = compiler.load_graph(leaf_path)
    raw = track(leaf)
    del raw["windows"][1]
    store_track(leaf, raw)
    leaf_path.write_text(editor.emit_graph_text(leaf), encoding="utf-8")
    doc = compiler.load_graph(path)
    adjust_cue_length(doc, "clip_07", 1)
    adjust_cue_length(doc, "clip_09", -1)
    path.write_text(editor.emit_graph_text(doc), encoding="utf-8")
    doc = compiler.load_graph(path)
    film = composition.read(doc)
    extent = (1920, 1080)
    _, _, _, frame, _, _, _ = whole.lower_program(doc, film, whole.overlay_atlas(film, extent), extent)
    assert any(op.opcode == "frame.select_cue" and _values(op) == (1858596, 1876323, 349083)
               for op in frame)
